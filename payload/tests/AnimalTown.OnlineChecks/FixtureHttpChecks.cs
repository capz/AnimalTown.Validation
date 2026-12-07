using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;

static class FixtureHttpChecks
{
    sealed class Handler(Func<HttpRequestMessage,CancellationToken,Task<HttpResponseMessage>> send):HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken cancellation)=>send(request,cancellation);
    }
    sealed class TrackedContent:ByteArrayContent
    {
        internal bool Disposed;
        internal TrackedContent():base([]){}
        protected override void Dispose(bool disposing){if(disposing)Disposed=true;base.Dispose(disposing);}
    }
    sealed class PendingContent(Action<CancellationToken> begin):HttpContent
    {
        protected override bool TryComputeLength(out long length){length=0;return false;}
        protected override Task SerializeToStreamAsync(Stream stream,TransportContext? context)=>throw new Exception("A cancellable snapshot is required");
        protected override async Task SerializeToStreamAsync(Stream stream,TransportContext? context,CancellationToken cancellation)
        {begin(cancellation);await Task.Delay(Timeout.Infinite,cancellation);}
    }
    static HttpResponseMessage Reply(int status,string[]? retryAfter=null,TrackedContent? content=null)
    {
        var result=new HttpResponseMessage((HttpStatusCode)status){Content=content??new TrackedContent()};
        if(retryAfter!=null)result.Headers.TryAddWithoutValidation("Retry-After",retryAfter);
        return result;
    }
    static async Task Refuse(Func<Task> action,Action<bool,string> check,string reason)
    {
        bool failed=false;try{await action();}catch(OperationCanceledException){failed=true;}
        check(failed,reason);
    }
    internal static async Task Run(Action<bool,string> check)
    {
        var original=new byte[]{0,1,255,42};var immutable=(byte[])original.Clone();
        using var content=new ByteArrayContent(original);content.Headers.ContentType=new MediaTypeHeaderValue("application/octet-stream");
        using var template=new HttpRequestMessage(HttpMethod.Put,"/checkpoint/frozen/page?offset=16384")
            {Version=HttpVersion.Version20,VersionPolicy=HttpVersionPolicy.RequestVersionOrLower,Content=content};
        template.Headers.Authorization=new AuthenticationHeaderValue("Bearer","fixture-token");
        template.Headers.TryAddWithoutValidation("X-Operation",new[]{"same-operation","same-page"});
        int sent=0;var waits=new List<int>();var throttles=new List<TrackedContent>();
        var success=Reply(200);success.Content=new StringContent("{\"acknowledged\":true}",Encoding.UTF8,"application/json");
        using(var handler=new Handler(async(request,cancellation)=>
        {
            sent++;
            check(request.Method==HttpMethod.Put&&request.RequestUri==new Uri("https://fixture.invalid/checkpoint/frozen/page?offset=16384"),"A retry preserves the exact method, offered upload and byte offset");
            check(request.Version==HttpVersion.Version20&&request.VersionPolicy==HttpVersionPolicy.RequestVersionOrLower,"A retry preserves the original HTTP version and policy");
            check(request.Headers.Authorization?.ToString()=="Bearer fixture-token"&&request.Headers.GetValues("X-Operation").SequenceEqual(new[]{"same-operation","same-page"}),"A retry preserves authorization and all original header values");
            check(request.Content?.Headers.ContentType?.ToString()=="application/octet-stream"&&(await request.Content.ReadAsByteArrayAsync(cancellation)).SequenceEqual(immutable),"A retry preserves the exact page bytes and content type");
            if(sent==1)
            {
                // Mutation after the first actual send must not retarget later attempts.
                original[0]=99;template.Method=HttpMethod.Delete;template.RequestUri=new Uri("/different",UriKind.Relative);
                template.Version=HttpVersion.Version11;template.VersionPolicy=HttpVersionPolicy.RequestVersionOrHigher;
                template.Headers.Authorization=new AuthenticationHeaderValue("Bearer","different");
                template.Headers.Remove("X-Operation");content.Headers.ContentType=new MediaTypeHeaderValue("text/plain");
            }
            if(sent==3)return success;
            var body=new TrackedContent();throttles.Add(body);return Reply(429,[sent==1?"1":"60"],body);
        }))
        using(var api=new HttpClient(handler){BaseAddress=new Uri("https://fixture.invalid"),Timeout=TimeSpan.FromSeconds(15)})
        using(var response=await FixtureHttp.SendWithDelay(api,template,(milliseconds,cancellation)=>
        {
            check(throttles[^1].Disposed,"The rejected response is disposed before waiting");
            waits.Add(milliseconds);return Task.CompletedTask;
        }))
        {
            check(ReferenceEquals(response,success)&&response.StatusCode==HttpStatusCode.OK,"The accepted final response reaches the original caller unchanged");
            check(await response.Content.ReadAsStringAsync()=="{\"acknowledged\":true}","The final response remains readable by the caller");
        }
        check(sent==3&&waits.SequenceEqual(new[]{1000,60000}),"Two bounded waits replay the same request at the production policy delays");

        await JsonReplay(check);
        await Refusals(check);
        await Cancellation(check);
    }
    static async Task JsonReplay(Action<bool,string> check)
    {
        using var template=new HttpRequestMessage(HttpMethod.Post,"https://fixture.invalid/setup")
            {Content=JsonContent.Create(new{id="original-operation",revision=7})};
        byte[] original=await template.Content.ReadAsByteArrayAsync();int sent=0;
        using var handler=new Handler(async(request,cancellation)=>
        {
            check((await request.Content!.ReadAsByteArrayAsync(cancellation)).SequenceEqual(original)&&request.Content.Headers.ContentType?.ToString()=="application/json; charset=utf-8","JSON setup retries retain the existing serializer bytes and media type");
            sent++;return Reply(sent==1?429:201,sent==1?["1"]:null);
        });
        using var api=new HttpClient(handler);
        using var response=await FixtureHttp.SendWithDelay(api,template,(_,_)=>Task.CompletedTask);
        check(sent==2&&response.StatusCode==HttpStatusCode.Created,"A required JSON setup call also uses the bounded policy");
    }
    static async Task Refusals(Action<bool,string> check)
    {
        foreach(string[]? header in new string[]?[]{null,[],[""],["0"],["61"],["-1"],["1.5"],["tomorrow"],[" 1"],["１"],["1","2"],["1, 2"]})
        {
            int sent=0,waited=0;var final=Reply(429,header);
            using var handler=new Handler((_,_)=>{sent++;return Task.FromResult(final);});using var api=new HttpClient(handler);
            using var request=new HttpRequestMessage(HttpMethod.Get,"https://fixture.invalid/status");
            using var response=await FixtureHttp.SendWithDelay(api,request,(_,_)=>{waited++;return Task.CompletedTask;});
            check(sent==1&&waited==0&&ReferenceEquals(response,final),"Missing, malformed, multiple or unbounded Retry-After cannot replay a request");
        }
        foreach(int status in new[]{200,400,401,403,409,500,503})
        {
            int sent=0,waited=0;var final=Reply(status,["1"]);
            using var handler=new Handler((_,_)=>{sent++;return Task.FromResult(final);});using var api=new HttpClient(handler);
            using var request=new HttpRequestMessage(HttpMethod.Post,"https://fixture.invalid/status");
            using var response=await FixtureHttp.SendWithDelay(api,request,(_,_)=>{waited++;return Task.CompletedTask;});
            check(sent==1&&waited==0&&ReferenceEquals(response,final),"Success and every non-429 refusal preserve the original response without replay");
        }
        int attempts=0,delays=0;
        using(var handler=new Handler((_,_)=>{attempts++;return Task.FromResult(Reply(429,["1"]));}))
        using(var api=new HttpClient(handler))
        using(var request=new HttpRequestMessage(HttpMethod.Get,"https://fixture.invalid/limited"))
        using(var response=await FixtureHttp.SendWithDelay(api,request,(_,_)=>{delays++;return Task.CompletedTask;}))
            check(attempts==3&&delays==2&&(int)response.StatusCode==429,"A third rejection remains a failure after exactly two waits");
        int failures=0;
        using(var handler=new Handler((_,_)=>{failures++;throw new HttpRequestException("synthetic transport failure");}))
        using(var api=new HttpClient(handler))
        using(var request=new HttpRequestMessage(HttpMethod.Post,"https://fixture.invalid/uncertain"))
        {
            bool failed=false;try{using var response=await FixtureHttp.SendWithDelay(api,request,(_,_)=>throw new Exception("must not wait"));}catch(HttpRequestException){failed=true;}
            check(failed&&failures==1,"An uncertain transport failure is never replayed");
        }
    }
    static async Task Cancellation(Action<bool,string> check)
    {
        using var stop=new CancellationTokenSource();int sent=0;var rejected=new TrackedContent();
        using var handler=new Handler((_,_)=>{sent++;return Task.FromResult(Reply(429,["60"],rejected));});using var api=new HttpClient(handler);
        using var request=new HttpRequestMessage(HttpMethod.Get,"https://fixture.invalid/cancel");
        await Refuse(async()=>
        {
            using var response=await FixtureHttp.SendWithDelay(api,request,(milliseconds,cancellation)=>
            {
                check(milliseconds==60000&&rejected.Disposed,"Cancellation is observed during the bounded wait after disposal");
                stop.Cancel();check(cancellation.IsCancellationRequested,"The backoff receives the caller's cancellation rather than an unrelated timer");
                return Task.Delay(milliseconds,cancellation);
            },stop.Token);
        },check,"Cancellation interrupts the wait rather than sending another attempt");
        check(sent==1,"A canceled wait cannot consume a second request");
        await Refuse(async()=>{using var response=await FixtureHttp.SendAsync(api,request,stop.Token);},check,"An already canceled call fails before its first send");
        check(sent==1,"An already canceled operation never reaches the handler");

        using var sending=new CancellationTokenSource();int sendAttempts=0;
        using var blockedHandler=new Handler(async(_,cancellation)=>
        {
            sendAttempts++;sending.Cancel();check(cancellation.IsCancellationRequested,"The in-flight handler observes caller cancellation before awaiting a timeout");
            await Task.Delay(Timeout.Infinite,cancellation);return Reply(200);
        });
        using var blockedApi=new HttpClient(blockedHandler);using var blockedRequest=new HttpRequestMessage(HttpMethod.Get,"https://fixture.invalid/pending");
        await Refuse(async()=>{using var response=await FixtureHttp.SendAsync(blockedApi,blockedRequest,sending.Token);},check,"Cancellation interrupts an in-flight send without transport replay");
        check(sendAttempts==1,"An interrupted send remains one uncertain attempt");
        using var snapshotStop=new CancellationTokenSource();int snapshotSends=0;
        using var snapshotHandler=new Handler((_,_)=>{snapshotSends++;return Task.FromResult(Reply(200));});
        using var snapshotApi=new HttpClient(snapshotHandler);
        using var snapshotRequest=new HttpRequestMessage(HttpMethod.Post,"https://fixture.invalid/body")
            {Content=new PendingContent(cancellation=>
            {
                snapshotStop.Cancel();check(cancellation.IsCancellationRequested,"The body snapshot observes caller cancellation before awaiting");
            })};
        await Refuse(async()=>{using var response=await FixtureHttp.SendAsync(snapshotApi,snapshotRequest,snapshotStop.Token);},check,"Cancellation interrupts the original body snapshot before any send");
        check(snapshotSends==0,"A canceled body snapshot cannot reach the server");
    }
}
