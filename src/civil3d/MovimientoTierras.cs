using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.EditorInput;
using Autodesk.AutoCAD.Runtime;
using Autodesk.Civil.ApplicationServices;
using Autodesk.Civil.DatabaseServices;
using System.Text.Json;
#if MUROS_HEADLESS
using AcApp = Autodesk.AutoCAD.ApplicationServices.Core.Application;
#else
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;
#endif

[assembly: CommandClass(typeof(Muros.Civil3D.MovimientoTierras))]
namespace Muros.Civil3D;

// Export native quantities on an isolated copy; never rebuild or save the DWG.
public class MovimientoTierras
{
    record ListInfo(string Name, string[] Types, bool CurveCorrection);
    record GroupInfo(string Name, string Alignment, ObjectId AlignmentId, ObjectId Id, double[] Stations,
                     ListInfo Cut, ListInfo Fill);

    static bool Matches(string? filter, string name) => filter == null || name.Equals(filter, StringComparison.OrdinalIgnoreCase);

    static void Status(string dir, object value)
    {
        var path = Path.Combine(dir, "resultado.json");
        File.WriteAllText(path + ".tmp", JsonSerializer.Serialize(value,
            new JsonSerializerOptions { WriteIndented = true }));
        File.Move(path + ".tmp", path, true);
    }

    [CommandMethod("MUROSMOVIMIENTOTIERRAS")]
    public void Export()
    {
        var doc = AcApp.DocumentManager.MdiActiveDocument;
        var ed = doc.Editor;
        var input = ed.GetString(new PromptStringOptions("\nRuta de metrado.json: ") { AllowSpaces = true });
        if (input.Status != PromptStatus.OK) return;
        var job = Path.GetFullPath(input.StringResult.Trim().Trim('"'));
        var dir = Path.GetDirectoryName(job)!;
        try
        {
            using var j = JsonDocument.Parse(File.ReadAllText(job));
            var cfg = j.RootElement;
            var work = Path.GetFullPath(cfg.GetProperty("working_dwg").GetString()!);
            var original = Path.GetFullPath(cfg.GetProperty("source_dwg").GetString()!);
            string? alignmentFilter = cfg.GetProperty("alignment").GetString();
            string? wallFilter = cfg.GetProperty("wall").GetString();
            var db = doc.Database;
            if (string.Equals(work, original, StringComparison.OrdinalIgnoreCase) ||
                !string.Equals(Path.GetFullPath(db.Filename), work, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Abra exclusivamente la copia temporal indicada por metrado.json.");
            var groups = new List<GroupInfo>();
            var ignored = new List<string>();
            var civil = CivilApplication.ActiveDocument;
            using (var tr = db.TransactionManager.StartTransaction())
            {
                foreach (ObjectId aid in civil.GetAlignmentIds())
                {
                    var a = (Alignment)tr.GetObject(aid, OpenMode.ForRead);
                    if (!Matches(alignmentFilter, a.Name)) continue;
                    foreach (ObjectId gid in a.GetSampleLineGroupIds())
                    {
                        var g = (SampleLineGroup)tr.GetObject(gid, OpenMode.ForRead);
                        if (!Matches(wallFilter, g.Name)) continue;
                        var lists = new List<ListInfo>();
                        foreach (QTOMaterialList ml in g.MaterialLists)
                        {
                            var types = ml.Select(m => m.QuantityType.ToString()).ToArray();
                            lists.Add(new ListInfo(ml.Name, types, ml.IsCurveCorrectionEnabled));
                        }
                        var cuts = lists.Where(l => l.Types.Length == 1 && l.Types[0] == "Cut").ToArray();
                        var fills = lists.Where(l => l.Types.Length == 1 && l.Types[0] == "Fill").ToArray();
                        // Detect by material type, not fixed wall IDs or exact list name.
                        bool relevant = wallFilter != null || lists.Any(l => l.Types.Any(t => t == "Cut" || t == "Fill" || t == "Earthwork"));
                        if (!relevant) { ignored.Add(a.Name + " / " + g.Name); continue; }
                        // Extra earthwork lists are ambiguous; never silently choose one.
                        var earthwork = lists.Where(l => l.Types.Any(t => t == "Cut" || t == "Fill" || t == "Earthwork")).ToArray();
                        if (cuts.Length != 1 || fills.Length != 1 || earthwork.Length != 2)
                            throw new InvalidOperationException($"{a.Name}/{g.Name}: se requiere exactamente una lista exclusiva Cut y una Fill, sin otras listas de movimiento de tierras (incluido Earthwork combinado). Encontradas {cuts.Length}/{fills.Length}. Listas: " + string.Join("; ", lists.Select(l => l.Name + " [" + string.Join(",", l.Types) + "]")));
                        var mappings = g.GetQTOMappingNames();
                        foreach (var list in new[] { cuts[0], fills[0] })
                            if (!mappings.Contains(list.Name)) throw new InvalidOperationException($"{g.Name}: lista sin mapping: {list.Name}");
                        var stations = g.GetSampleLineIds().Cast<ObjectId>()
                            .Select(id => ((SampleLine)tr.GetObject(id, OpenMode.ForRead)).Station).OrderBy(s => s).ToArray();
                        if (stations.Length < 2 || stations.Any(s => !double.IsFinite(s)) || stations.Zip(stations.Skip(1)).Any(p => p.Second <= p.First))
                            throw new InvalidOperationException($"{g.Name}: progresivas inválidas, duplicadas o insuficientes.");
                        groups.Add(new GroupInfo(g.Name, a.Name, aid, gid, stations, cuts[0], fills[0]));
                    }
                }
                tr.Commit();
            }
            if (groups.Count == 0) throw new InvalidOperationException("No se encontraron grupos con listas de corte y relleno en el alcance solicitado.");
            if (groups.GroupBy(g => (g.AlignmentId, g.Name.ToUpperInvariant())).Any(g => g.Count() > 1))
                throw new InvalidOperationException("Nombres de grupos duplicados en el mismo alineamiento.");
            // Sample ranges may be partial, span several regions or sample independent TINs.
            // No assumption about corridor names, region counts or coverage of a corridor.
            var ordered = groups.OrderBy(g => g.Name, StringComparer.OrdinalIgnoreCase).ThenBy(g => g.Alignment, StringComparer.OrdinalIgnoreCase).ThenBy(g => g.Stations[0]).ToArray();
            var reports = new List<object>();
            var reportDir = Path.Combine(dir, "reportes"); Directory.CreateDirectory(reportDir);
            // Export native XML directly, without stylesheets.
            for (int i = 0; i < ordered.Length; i++)
            {
                var g = ordered[i];
                foreach (var pair in new[] { (Kind: "corte", List: g.Cut), (Kind: "relleno", List: g.Fill) })
                {
                    var stem = $"{i + 1:D4}-{pair.Kind}";
                    var xml = Path.Combine(reportDir, stem + ".xml");
                    ed.WriteMessage($"\n{g.Name}: {pair.List.Name}");
                    SampleLineGroup.ReportQuantities(g.Id, pair.List.Name, xml, "");
                    if (!File.Exists(xml) || new FileInfo(xml).Length == 0) throw new InvalidOperationException("No se generó " + xml);
                    reports.Add(new { muro = g.Name, alignment = g.Alignment, tipo = pair.Kind, lista = pair.List.Name,
                        curve_correction = pair.List.CurveCorrection, stations = g.Stations,
                        xml = "reportes/" + stem + ".xml" });
                }
            }
            Status(dir, new { ok = true, stage = "xml", reports, ignored_groups = ignored,
                expected_groups = ordered.Select(g => new { muro = g.Name, alignment = g.Alignment }) });
            ed.WriteMessage($"\nExportados {reports.Count} XML nativos de {ordered.Length} grupos. DWG original intacto.");
        }
        catch (System.Exception e)
        {
            Status(dir, new { ok = false, error = e.ToString() });
            ed.WriteMessage("\nERROR: " + e);
        }
    }
}
