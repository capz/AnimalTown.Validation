namespace Dolphin.Graphics
{
    internal readonly struct Vector2 {internal readonly float X,Y;internal Vector2(float x,float y){X=x;Y=y;}}
    internal readonly struct Vector3 {internal readonly float X,Y,Z;internal Vector3(float x,float y,float z){X=x;Y=y;Z=z;}}
    internal readonly struct Color32 {internal readonly uint Packed;internal static Color32 White=>new Color32(0xffffffff);private Color32(uint value){Packed=value;}}
    internal readonly struct VertexPositionNormalColorTexture
    {
        internal readonly Vector3 Position,Normal;internal readonly Color32 Color;internal readonly Vector2 TextureCoordinate;
        internal VertexPositionNormalColorTexture(Vector3 position,Vector3 normal,Color32 color,Vector2 textureCoordinate)
        {Position=position;Normal=normal;Color=color;TextureCoordinate=textureCoordinate;}
    }
    internal enum CullMode {Back}internal enum LightingMode {Unlit}
    internal sealed class Material {internal Color32 Color;internal CullMode Cull;internal LightingMode Lighting;}
    internal class Mesh : IDisposable
    {
        internal static int Bytes;private readonly int capacity;private bool disposed;
        protected Mesh(int handle){capacity=handle;Bytes+=capacity;}
        public void Dispose(){if(disposed)throw new Exception("Snow mesh double disposal");disposed=true;Bytes-=capacity;}
    }
    internal sealed class Transform {}
    internal sealed class Renderer {internal void DrawMesh(Mesh mesh,Material material,Transform pose){}}
}
internal static class NativeFrame
{
    internal static int Create(Dolphin.Graphics.VertexPositionNormalColorTexture[] vertices,int count,ushort[] indices,int indexCount)
        =>count*36+indexCount*2;
    internal static int Recycle(int capacity,Dolphin.Graphics.VertexPositionNormalColorTexture[] vertices,int count,ushort[] indices,int indexCount)
        =>count*36+indexCount*2<=capacity?1:0;
}
namespace Hypercube.GameCube {}
