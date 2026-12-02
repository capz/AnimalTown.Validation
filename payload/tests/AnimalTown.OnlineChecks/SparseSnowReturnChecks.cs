using AnimalTown;

internal static class SparseSnowReturnChecks
{
    internal static void Run(Action<bool,string> check)
    {
        var assertions=new Checks(check);
        for(int pattern=0;pattern<4;pattern++)SparseSnowReturnFixture.Run(new Files(),pattern,assertions);
    }
    sealed class Checks:ISparseSnowChecks
    {
        readonly Action<bool,string> check;
        internal Checks(Action<bool,string> check){this.check=check;}
        public void Check(bool condition,string message)=>check(condition,message);
    }
    sealed class Files:ISaveStorage
    {
        readonly Dictionary<string,byte[]> files=[];
        public byte[] Read(string name)=>files.TryGetValue(name,out var bytes)?(byte[])bytes.Clone():throw new FileNotFoundException();
        public void Write(string name,byte[] bytes)=>files[name]=(byte[])bytes.Clone();
    }
}
