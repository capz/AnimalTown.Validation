using AnimalTown;
using Dolphin.Graphics;

internal static class TreeRenderingChecks
{
    private sealed class TestMesh(int token) : Mesh(token) { }

    internal static void Run(Action<bool,string> check)
    {
        int[] triangles={84,68,60,84};
        check(LowPolyTree.KindCount==triangles.Length,"each tree species has one shared mesh");
        for(int kind=0;kind<LowPolyTree.KindCount;kind++){
            var tree=LowPolyTree.Build(kind);
            var reference=LowPolyTree.Build(kind);
            int count=tree.Triangles*3;
            check(tree.Triangles==triangles[kind]&&tree.Ambient.SequenceEqual(reference.Ambient),
                "AO keeps the existing triangle counts and repeats exactly on rebuild");
            check(tree.Ambient[0]==223&&tree.Ambient.Take(count).Min()>=221&&tree.Ambient.Take(count).Max()==255,
                "trunk contact is softly shaded and exposed vertices retain full brightness");
            if(kind==2)check(tree.Ambient[25*3]==221,"the center of a pine cone underside receives the deepest occlusion");
            Array.Fill(reference.Ambient,(byte)255);

            var vertices=new VertexPositionColorTexture[count];
            var unshaded=new VertexPositionColorTexture[count];
            uint[] spring=new uint[count];
            for(int season=0;season<4;season++){
                LowPolyTrees.WriteVertices(tree,kind,season,1.25f,vertices);
                LowPolyTrees.WriteVertices(reference,kind,season,1.25f,unshaded);
                bool changedPalette=false,shaded=false;
                for(int i=0;i<count;i++){
                    var vertex=vertices[i];var original=unshaded[i];
                    check(vertex.Color.A==255&&vertex.Color.R<=original.Color.R&&vertex.Color.G<=original.Color.G&&vertex.Color.B<=original.Color.B,
                        "baked AO only darkens the original RGB palette and keeps opaque alpha");
                    check(vertex.Position.Equals(original.Position)&&vertex.TextureCoordinate.Equals(original.TextureCoordinate),
                        "vertex layout, part order and mipmapped detail coordinates survive AO");
                    shaded|=vertex.Color.Packed!=original.Color.Packed;
                    if(season==0)spring[i]=vertex.Color.Packed;
                    changedPalette|=spring[i]!=vertex.Color.Packed;
                }
                check(shaded&&changedPalette==(season==2&&(kind==0||kind==LowPolyTree.Cherry)||season==3&&kind!=1),
                    "shading preserves the expected seasonal changes and evergreen palettes");
            }
        }

        var cherry=LowPolyTree.Build(LowPolyTree.Cherry);
        var deciduous=LowPolyTree.Build(0);
        float Extent(LowPolyTree tree,int axis)=>Enumerable.Range(0,tree.Triangles*3).Max(i=>Math.Abs(tree.Positions[i*3+axis]));
        check(Extent(cherry,0)>Extent(deciduous,0)&&Extent(cherry,1)<Extent(deciduous,1),"cherry canopies have a wider and lower silhouette");
        var dormant=new VertexPositionColorTexture[cherry.Triangles*3];
        var blooming=new VertexPositionColorTexture[dormant.Length];
        LowPolyTrees.WriteVertices(cherry,LowPolyTree.Cherry,0,1,dormant);
        LowPolyTrees.WriteVertices(cherry,LowPolyTree.Cherry,0,1,blooming,bloom:true);
        for(int i=0;i<dormant.Length;i++){
            var a=dormant[i];var b=blooming[i];
            check(a.Position.Equals(b.Position)&&a.TextureCoordinate.Equals(b.TextureCoordinate),"bloom reuses cherry geometry and texture coordinates");
            check(i<24*3?a.Color.Packed==b.Color.Packed:b.Color.R>b.Color.G&&b.Color.B>b.Color.G,"only the canopy turns pink");
        }
        int canopy=24*3,basePink=0,lightPink=0,darkPink=0;
        int[] baseGreen={0,109,153,216};
        for(int part=1;part<baseGreen.Length;part++)for(int t=0;t<cherry.Triangles;t++)if(cherry.Parts[t]==part){
            for(int v=0;v<3;v++){
                int original=(baseGreen[part]*cherry.Ambient[t*3+v]+127)/255;
                int actual=blooming[canopy++].Color.G;
                if(actual==original)basePink++;
                else if(actual>original)lightPink++;
                else darkPink++;
            }
        }
        check(basePink>0&&lightPink>0&&darkPink>0,"coarse blossom noise blends the base pink with lighter and darker patches");

        int[] kinds={2,0,1,2,1,LowPolyTree.Cherry,0};
        var poses=kinds.Select(_=>new Transform()).ToArray();
        var meshes=new Mesh[kinds.Length];var transforms=new Transform[kinds.Length];
        int total=0;
        for(int kind=0;kind<LowPolyTree.KindCount;kind++){
            var shared=new TestMesh(kind+1);
            int[] expected=Enumerable.Range(0,kinds.Length-1).Where(i=>kinds[i]==kind).ToArray();
            int used=LowPolyTrees.WriteBatch(shared,kind,kinds,poses,kinds.Length-1,meshes,transforms);
            check(used==expected.Length,"the original per-kind batches include only selected instances");
            for(int i=0;i<used;i++)check(ReferenceEquals(meshes[i],shared)&&ReferenceEquals(transforms[i],poses[expected[i]]),
                "every tree of one kind uses the same mesh with its own original transform");
            total+=used;
        }
        check(total==kinds.Length-1,"every selected tree is submitted exactly once");
    }
}
