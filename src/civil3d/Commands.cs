using Autodesk.AutoCAD.ApplicationServices;
using Autodesk.AutoCAD.DatabaseServices;
using Autodesk.AutoCAD.EditorInput;
using Autodesk.AutoCAD.Geometry;
using Autodesk.AutoCAD.Runtime;
using Autodesk.Civil.ApplicationServices;
using Autodesk.Civil.DatabaseServices;
using Autodesk.Civil.Runtime;
using System.Text.Json;
using System.Text.RegularExpressions;
using CAssembly = Autodesk.Civil.DatabaseServices.Assembly;
using CPoint = Autodesk.Civil.DatabaseServices.Point;
#if MUROS_HEADLESS
using AcApp = Autodesk.AutoCAD.ApplicationServices.Core.Application;
#else
using AcApp = Autodesk.AutoCAD.ApplicationServices.Application;
#endif
using AcEntity = Autodesk.AutoCAD.DatabaseServices.Entity;

[assembly: CommandClass(typeof(Muros.Civil3D.Commands))]
namespace Muros.Civil3D;

public class Commands
{
    const double Tol = 1e-5;
    static readonly string[] Parts = {"exc_aux", "exc_fondo", "exc_izq", "exc_der", "muro_aux", "pantalla", "zapata", "solado_talon", "solado_dentellon", "solado_puntera", "proy_izq", "proy_der", "relleno_ref", "proy_puntera", "proy_talud_izq", "proy_talud_der"};
    static string Norm(string? s) => Regex.Replace(s ?? "", "[^a-zA-Z0-9]", "").ToLowerInvariant();
    static string Prop(object o,string name) => o.GetType().GetProperty(name)?.GetValue(o)?.ToString() ?? "";
    static string Resource(Subassembly s,string x) { try { return s.GetResourceString(x); } catch { return ""; } }
    static T Find<T>(Subassembly s,IEnumerable<T> ps,params string[] names)
    {
        var wanted=names.Select(Norm).ToHashSet();
        var items=ps.ToList();
        var matches=items.Where(p=> {
            string n=Prop(p!,"Key"),d=Prop(p!,"DisplayName");
            return new[]{n,d,Resource(s,d),Resource(s,n)}.Any(v=>wanted.Contains(Norm(v)));
        }).ToList();
        if(matches.Count!=1) throw new InvalidOperationException($"{s.Name}: parámetro {string.Join('/',names)} no identificado de modo único. Disponibles: "+string.Join("; ",items.Select(p=>$"{Prop(p!,"Key")} | {Prop(p!,"DisplayName")} | {Resource(s,Prop(p!,"DisplayName"))} = {Prop(p!,"Value")}")));
        return matches[0];
    }
    static ParamLong LinkCount(Subassembly s) => Find(s,s.ParamsLong.Cast<ParamLong>(),"No. of Links","Number of Links","NumLinks","nLinks","NumberOfLinks","NoOfLinks","Links","NLinks");
    static void Number(Subassembly s,double v,params string[] keys)
    {
        var p=Find(s,s.ParamsDouble.Cast<ParamDouble>(),keys); p.Value=v;
        if(Math.Abs(p.Value-v)>Tol) throw new InvalidOperationException(s.Name+": parámetro no aplicado: "+keys[0]);
    }
    static string Code(Subassembly s,params string[] keys) => Find(s,s.ParamsString.Cast<ParamString>(),keys).Value;
    static void CheckCode(Subassembly s,string expected,params string[] keys)
    {
        if(Code(s,keys).Trim()!=expected) throw new InvalidOperationException($"{s.Name}: {keys[0]} debe ser '{expected}' (plantilla).");
    }
    static void ValidateCodes(Subassembly s,string id,string link,string shape)
    {
        CheckCode(s,link,"Link Codes","LinkCodes"); CheckCode(s,id,"Point Codes","PointCodes");
        if(shape!="") CheckCode(s,shape,"Shape Codes","ShapeCodes");
    }
    static IEnumerable<ObjectId> Ids(CAssembly a) => a.Groups.Cast<AssemblyGroup>().SelectMany(g=>g.GetSubassemblyIds().Cast<ObjectId>()).Distinct();
    static CPoint[] Points(Subassembly s) => s.Points.Cast<CPoint>().OrderBy(p=>p.Index).ToArray();
    static double[][] ReadPoints(JsonElement e) => e.EnumerateArray().Select(p=>p.EnumerateArray().Select(v=>v.GetDouble()).ToArray()).ToArray();
    static bool Close(double a,double b)=>Math.Abs(a-b)<Tol;
    static CPoint Hook(Subassembly s,double[] parentOrigin,double[] target)
    {
        var points=Points(s); if(points.Length==0) throw new InvalidOperationException(s.Name+": sin puntos.");
        var p0=points[0];
        var match=points.Where(p=>Close(p.Offset-p0.Offset,target[0]-parentOrigin[0])&&Close(p.Elevation-p0.Elevation,target[1]-parentOrigin[1])).ToArray();
        if(match.Length==0) throw new InvalidOperationException($"{s.Name}: no se encontró conexión ({target[0]},{target[1]}). Puntos: "+string.Join("; ",points.Select(p=>$"{p.Index}: {p.Offset}, {p.Elevation}")));
        return match[0]; // El cierre de una forma puede repetir el vértice inicial.
    }
    static void CheckOrigin(Subassembly s,double[] expected)
    {
        var o=s.OffsetToAssembly;
        if(!Close(o.X,expected[0])||!Close(o.Y,expected[1])) throw new InvalidOperationException($"{s.Name}: origen ({o.X},{o.Y}); esperado ({expected[0]},{expected[1]}).");
    }
    static void ConfigureMulti(Subassembly s,double[][] pts,string shape)
    {
        int count=pts.Length-1;
        var num=LinkCount(s); num.Value=count;
        if(num.Value!=count) throw new InvalidOperationException(s.Name+": número de enlaces no aplicado.");
        double sign=s.Side.ToString() switch {"Right"=>1,"Left"=>-1,_=>throw new InvalidOperationException(s.Name+": lado desconocido")};
        for(int i=1;i<=12;i++) {
            double dx=i<=count?sign*(pts[i][0]-pts[i-1][0]):0, dz=i<=count?pts[i][1]-pts[i-1][1]:0;
            Number(s,dx,"dW"+i,"Width"+i); Number(s,dz,"dZ"+i,"DeltaZ"+i);
        }
        s.Run();
        if(s.Links.Count!=count) throw new InvalidOperationException($"{s.Name}: {s.Links.Count} enlaces, esperados {count}.");
        if(shape!="" && s.Shapes.Count!=1) throw new InvalidOperationException(s.Name+": no se generó una forma cerrada.");
        foreach(var p in pts) Hook(s,pts[0],p);
        CheckOrigin(s,pts[0]);
    }
    static double ValidateSlope(Subassembly s,string side,bool projected=false,bool validateSlopeValue=true)
    {
        if(s.Side.ToString()!=side) throw new InvalidOperationException(s.Name+": lado de talud incorrecto.");
        double slope=Find(s,s.ParamsDouble.Cast<ParamDouble>(),"Slope").Value;
        if(!double.IsFinite(slope)) throw new InvalidOperationException(s.Name+": pendiente no finita.");
        if(validateSlopeValue && !Close(slope,1)&&!Close(slope,100)) throw new InvalidOperationException(s.Name+": pendiente de corte no es +1:1.");
        var p=Find(s,s.ParamsLong.Cast<ParamLong>(),"Add Link In","AddLinkIn","LinkIn","CutFill","CutOrFill");
        bool cut=false;
        var accepted=projected?new[]{"cutandfill","cutfill","corteyrelleno","desmonteyterraplen"}:new[]{"cutonly","solocorte","solodesmonte"};
        for(uint i=0;i<p.EnumCount();i++) {
            string n="",d=""; int v=0;
            p.GetEnumData(i,ref n,ref d,ref v);
            if(p.Value==v && new[]{n,d,Resource(s,n),Resource(s,d)}.Any(x=>accepted.Contains(Norm(x)))) cut=true;
        }
        if(!cut) throw new InvalidOperationException(s.Name+": Add Link In debe ser "+(projected?"Cut and Fill.":"Cut Only."));
        // Omit Link is preserved, and the actual layout link is checked after Run.
        return slope;
    }
    static void Status(string dir,object info)
    {
        string path=Path.Combine(dir,"resultado.json"),tmp=path+".tmp";
        File.WriteAllText(tmp,JsonSerializer.Serialize(info,new JsonSerializerOptions{WriteIndented=true})); File.Move(tmp,path,true);
    }
    static string S(JsonElement e,string key)=>e.GetProperty(key).GetString()!;
    static string? NullableS(JsonElement e,string key)=>e.GetProperty(key).GetString();
    static double[] V(JsonElement e,string key)=>e.GetProperty(key).EnumerateArray().Select(v=>v.GetDouble()).ToArray();

    const string DimLayer = "COTAS_ASSEMBLY";
    const string DimStyle = "MUROS_ASSEMBLY";
    static ObjectId PrepareDimensionStyle(Database db,Transaction tr)
    {
        var layers=(LayerTable)tr.GetObject(db.LayerTableId,OpenMode.ForRead);
        if(!layers.Has(DimLayer)) {
            layers.UpgradeOpen(); var layer=new LayerTableRecord {Name=DimLayer,
                Color=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByAci,7)};
            layers.Add(layer); tr.AddNewlyCreatedDBObject(layer,true);
        }
        var styles=(DimStyleTable)tr.GetObject(db.DimStyleTableId,OpenMode.ForRead);
        // Dedicated styles: do not change the current dimension style or the Civil code set style.
        if(styles.Has(DimStyle)) throw new InvalidOperationException("Estilo de cota reservado ya existe en la plantilla: "+DimStyle);
        var texts=(TextStyleTable)tr.GetObject(db.TextStyleTableId,OpenMode.ForRead);
        if(texts.Has(DimStyle)) throw new InvalidOperationException("Estilo de texto reservado ya existe en la plantilla: "+DimStyle);
        texts.UpgradeOpen();
        var ts=new TextStyleTableRecord {Name=DimStyle,FileName="txt.shx",TextSize=0};
        var tsId=texts.Add(ts); tr.AddNewlyCreatedDBObject(ts,true);
        styles.UpgradeOpen();
        var ds=new DimStyleTableRecord {Name=DimStyle,Dimtxsty=tsId,
            Dimlunit=2,Dimdec=2,Dimzin=0,Dimlfac=1,Dimscale=1,Dimrnd=0,
            Dimtxt=.10,Dimasz=.035,Dimexo=.035,Dimexe=.035,Dimgap=.025,
            Dimtad=1,Dimtih=false,Dimtoh=false,Dimalt=false,Dimtol=false,Dimlim=false,
            Dimclrd=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByLayer,256),
            Dimclre=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByLayer,256),
            Dimclrt=Autodesk.AutoCAD.Colors.Color.FromColorIndex(Autodesk.AutoCAD.Colors.ColorMethod.ByLayer,256)};
        var id=styles.Add(ds); tr.AddNewlyCreatedDBObject(ds,true); return id;
    }
    static Point3d DrawingPoint(JsonElement reference,Point3d loc,Dictionary<string,(Subassembly sub,double[][] points)> done)
    {
        var part=done[S(reference,"part")]; var target=V(reference,"point");
        var vertex=Hook(part.sub,part.points[0],target);
        var first=Points(part.sub)[0]; var offset=part.sub.OffsetToAssembly;
        // Read actual native vertex and actual subassembly offset, rather than using CSV coordinates as dimension endpoints.
        return new Point3d(loc.X+offset.X+vertex.Offset-first.Offset,
            loc.Y+offset.Y+vertex.Elevation-first.Elevation,loc.Z);
    }
    static List<object> AddDimensions(JsonElement wall,Point3d loc,Dictionary<string,(Subassembly sub,double[][] points)> done,
        Database db,Transaction tr,BlockTableRecord ms,ObjectId style)
    {
        var result=new List<object>();
        foreach(var d in wall.GetProperty("annotations").EnumerateArray()) {
            string id=S(d,"id"),axis=S(d,"axis");
            if(axis!="x"&&axis!="y") throw new InvalidOperationException("Eje de cota inválido: "+axis);
            var p=DrawingPoint(d.GetProperty("a"),loc,done); var q=DrawingPoint(d.GetProperty("b"),loc,done);
            var line=V(d,"line"); var dp=new Point3d(loc.X+line[0],loc.Y+line[1],loc.Z);
            var expected=d.GetProperty("expected").GetDouble();
            double measured=axis=="x"?Math.Abs(p.X-q.X):Math.Abs(p.Y-q.Y);
            if(!Close(measured,expected)) throw new InvalidOperationException($"{S(wall,"name")}/{id}: medida geométrica {measured}, esperada {expected}.");
            var dim=new RotatedDimension(axis=="x"?0:Math.PI/2,p,q,dp,"",style);
            dim.SetDatabaseDefaults(db); dim.DimensionStyle=style; dim.Layer=DimLayer; dim.DimensionText="";
            ms.AppendEntity(dim); tr.AddNewlyCreatedDBObject(dim,true);
            dim.RecomputeDimensionBlock(true);
            if(!Close(dim.Measurement,expected)) throw new InvalidOperationException($"{S(wall,"name")}/{id}: medida AutoCAD {dim.Measurement}, esperada {expected}.");
            result.Add(new{id,expected,measured=dim.Measurement,handle=dim.Handle.ToString()});
        }
        return result;
    }
    static bool RetainWorkingCopy(Document doc,Database db,string work)
    {
        // Never delete a drawing still open under its temporary name. The final output is independent.
        try {
            if(string.Equals(Path.GetFullPath(doc.Name),work,StringComparison.OrdinalIgnoreCase)||
               string.Equals(Path.GetFullPath(db.Filename),work,StringComparison.OrdinalIgnoreCase)) return true;
            File.Delete(work);
            return File.Exists(work);
        } catch(System.Exception) { return true; }
    }

    [CommandMethod("MUROSASSEMBLIES")]
    public void Generate()
    {
        var doc=AcApp.DocumentManager.MdiActiveDocument; var ed=doc.Editor; var db=doc.Database;
        var r=ed.GetString(new PromptStringOptions("\nRuta de assemblies.json: "){AllowSpaces=true}); if(r.Status!=PromptStatus.OK)return;
        string input=Path.GetFullPath(r.StringResult.Trim().Trim('"')),dir=Path.GetDirectoryName(input)!;
        var created=new List<object>();
        try {
            using var json=JsonDocument.Parse(File.ReadAllText(input)); var root=json.RootElement;
            if(root.GetProperty("schema").GetInt32()!=4||S(root,"units")!="m") throw new InvalidOperationException("Manifest incompatible.");
            string work=Path.GetFullPath(S(root,"working_dwg"));
            // Fail closed if invoked in the project drawing rather than the isolated temporary copy.
            if(Path.GetFileName(work)!="trabajo.dwg"||!Path.GetFileName(Path.GetDirectoryName(work)!).StartsWith("muros-civil3d-",StringComparison.Ordinal)||
               !string.Equals(Path.GetFullPath(db.Filename),work,StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Abra únicamente la copia temporal trabajo.dwg indicada por este lote.");
            var civil=CivilApplication.ActiveDocument;
            if(civil==null) throw new InvalidOperationException("Abra Civil 3D, no AutoCAD estándar.");
            if(db.Insunits!=UnitsValue.Meters) throw new InvalidOperationException("La plantilla debe tener INSUNITS=6 (metros).");
            string dest=Path.Combine(dir,"assemblies.dwg"); if(File.Exists(dest)) throw new InvalidOperationException("El DWG ya existe; genere otro lote.");
            using(var tr=db.TransactionManager.StartTransaction()) {
                if(civil.AssemblyCollection.Count!=1) throw new InvalidOperationException("La plantilla debe contener solo el ensamblaje maestro.");
                var master=(CAssembly)tr.GetObject(civil.AssemblyCollection.Cast<ObjectId>().Single(),OpenMode.ForWrite);
                if(master.Name!=S(root,"master")||master.CodeSetStyleName!=S(root,"style")) throw new InvalidOperationException($"Maestro/estilo incorrectos: {master.Name} / {master.CodeSetStyleName}");
                var source=Ids(master).Select(id=>(Subassembly)tr.GetObject(id,OpenMode.ForRead)).ToDictionary(s=>s.Name,StringComparer.Ordinal);
                if(!source.Keys.ToHashSet().SetEquals(Parts)) throw new InvalidOperationException("Subensamblajes de plantilla: "+string.Join(", ",source.Keys));
                foreach(string id in Parts) {
                    string link=id.EndsWith("_aux")?"aux":id.StartsWith("exc_")?"exc":id.StartsWith("solado_")?"solado":id.StartsWith("proy_")?"proy":id=="relleno_ref"?"relleno_ref":"muro";
                    string shape=link=="solado"?"solado":link=="muro"?"concreto":"";
                    ValidateCodes(source[id],id,link,shape);
                    if(id=="exc_izq"||id=="exc_der") ValidateSlope(source[id],id=="exc_izq"?"Left":"Right");
                    else if(id.StartsWith("proy_talud_")) {
                        var side=id.EndsWith("izq")?"Left":"Right";
                        double slope=ValidateSlope(source[id],side,true,false);
                        ed.WriteMessage($"\nPlantilla {id}: pendiente nativa {slope}; se conservará sin cambios.");
                    } else _=LinkCount(source[id]);
                }
                // Validar la jerarquía nueva en el maestro antes de replicar.
                var newHooks=new Dictionary<string,string>{{"relleno_ref","proy_der"},{"proy_puntera","relleno_ref"},{"proy_talud_izq","proy_izq"},{"proy_talud_der","proy_puntera"}};
                foreach(var pair in newHooks) {
                    if(source[pair.Key].SubassemblyHookTo!=source[pair.Value].ObjectId)
                        throw new InvalidOperationException($"Plantilla: {pair.Key} debe conectarse a {pair.Value}.");
                }
                CheckOrigin(source["proy_izq"],new double[]{0,0}); CheckOrigin(source["proy_der"],new double[]{0,0});
                var ms=(BlockTableRecord)tr.GetObject(SymbolUtilityServices.GetBlockModelSpaceId(db),OpenMode.ForWrite);
                var originals=ms.Cast<ObjectId>().ToArray();
                var dimensionStyle=PrepareDimensionStyle(db,tr);
                // Preserve all style definitions in the copied DWG. Remove only master and its original annotations at the end.
                foreach(var wall in root.GetProperty("walls").EnumerateArray()) {
                    string name=S(wall,"name"); var pos=V(wall,"location"); var loc=new Point3d(pos[0],pos[1],pos[2]);
                    ed.WriteMessage("\nGenerando "+name);
                    var a=(CAssembly)tr.GetObject(civil.AssemblyCollection.Add(name,master.Type,loc,master.StyleId,master.CodeSetStyleId),OpenMode.ForWrite);
                    a.CodeSetStyleName=master.CodeSetStyleName;
                    var done=new Dictionary<string,(Subassembly sub,double[][] points)>();
                    var projectedSlopes=new Dictionary<string,double>();
                    foreach(var part in wall.GetProperty("parts").EnumerateArray()) {
                        string id=S(part,"id"),code=S(part,"code"),shape=S(part,"shape"); var pts=ReadPoints(part.GetProperty("points"));
                        string? parent=NullableS(part,"parent"),side=NullableS(part,"side");
                        ObjectId sid; CPoint? hook=null;
                        if(parent==null) {
                            var g=a.CopySubassembly(source[id].ObjectId);
                            sid=g.GetSubassemblyIds().Cast<ObjectId>().Single();
                        } else {
                            var pr=done[parent]; hook=Hook(pr.sub,pr.points[0],pts[0]);
                            sid=a.CopySubassembly(source[id].ObjectId,hook);
                        }
                        var s=(Subassembly)tr.GetObject(sid,OpenMode.ForWrite);
                        // Some Civil releases assign copy suffixes; codes are the stable identifiers, not global display names.
                        s.Name=name+"-"+id;
                        ValidateCodes(s,id,code,shape);
                        if(side!=null) {
                            bool projected=id.StartsWith("proy_talud_");
                            // La plantilla es la fuente de verdad: no sobrescribir la pendiente proyectada.
                            double slope=ValidateSlope(s,side,projected,!projected);
                            if(projected && !Close(slope,ValidateSlope(source[id],side,true,false)))
                                throw new InvalidOperationException(id+": la copia no conserva la pendiente de la plantilla.");
                            s.Run(); CheckOrigin(s,pts[0]);
                            if(projected) {
                                double actual=ValidateSlope(s,side,true,false);
                                if(!Close(actual,slope)) throw new InvalidOperationException(id+": la regeneración cambió la pendiente.");
                                projectedSlopes[id]=actual;
                            }
                            if(s.Links.Count<1) throw new InvalidOperationException(id+": talud sin enlace en layout");
                        }
                        else ConfigureMulti(s,pts,shape);
                        if(parent!=null && (s.SubassemblyHookTo!=done[parent].sub.ObjectId || s.PointIndexHookTo!=hook!.Index)) throw new InvalidOperationException(id+": conexión perdida.");
                        done.Add(id,(s,pts));
                    }
                    if(Ids(a).Count()!=done.Count) throw new InvalidOperationException(name+": cantidad de componentes incorrecta.");
                    // Revalidar después de terminar todas las conexiones; Run puede propagar cambios.
                    foreach(var item in done) CheckOrigin(item.Value.sub,item.Value.points[0]);
                    var dimensions=AddDimensions(wall,a.Location,done,db,tr,ms,dimensionStyle);
                    var label=V(wall,"label");
                    var text=new MText(); text.SetDatabaseDefaults(db); text.Contents=name; text.TextHeight=.35;
                    text.Attachment=Autodesk.AutoCAD.DatabaseServices.AttachmentPoint.MiddleCenter; text.Location=new Point3d(loc.X+label[0],loc.Y+label[1],0);
                    ms.AppendEntity(text); tr.AddNewlyCreatedDBObject(text,true);
                    created.Add(new{name,subassemblies=done.Keys.ToArray(),dimensions,pendientes_proyectadas_nativas=projectedSlopes,area_concreto=wall.GetProperty("area_concreto").GetDouble(),area_solado=wall.GetProperty("area_solado").GetDouble(),relleno_control=wall.GetProperty("relleno_control")});
                }
                if(created.Count==0) throw new InvalidOperationException("Sin ensamblajes.");
                // El maestro es una copia desechable. Suprimir también cotas y textos originales de la plantilla.
                var masterIds=source.Values.Select(s=>s.ObjectId).ToHashSet(); var masterId=master.ObjectId;
                master.Erase();
                foreach(var id in originals) {
                    if(id==masterId||masterIds.Contains(id)||id.IsErased)continue;
                    if(tr.GetObject(id,OpenMode.ForWrite,false) is AcEntity ent) {
                        // Do not silently delete another civil object, xref or geometry unrelated to the template.
                        if(ent is Dimension || ent is DBText || ent is MText) ent.Erase();
                        else throw new InvalidOperationException("Objeto extra de plantilla: "+ent.GetType().FullName+". Limpie el maestro.");
                    }
                }
                tr.Commit();
            }
            if(civil.AssemblyCollection.Count!=created.Count) throw new InvalidOperationException("Cantidad final de ensamblajes no coincide; no se guardará el DWG.");
            db.SaveAs(dest,DwgVersion.Current);
            bool workRetained=RetainWorkingCopy(doc,db,work);
            Status(dir,new{ok=true,dwg=dest,working_dwg=work,work_retained=workRetained,assemblies=created});
            ed.WriteMessage("\nDWG generado: "+dest);
            if(workRetained) ed.WriteMessage("\nLa copia temporal puede eliminarse tras cerrar ese dibujo: "+work);
        } catch(System.Exception ex) {
            Status(dir,new{ok=false,error=ex.ToString(),assemblies=created}); ed.WriteMessage("\nERROR: "+ex);
        }
    }
}
