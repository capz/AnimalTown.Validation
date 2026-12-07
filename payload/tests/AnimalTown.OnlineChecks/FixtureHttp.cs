using AnimalTown.Online;

// Host fixtures use the same throttling policy as the console. Only an explicit
// rejected request may replay; uncertain transport outcomes remain failures.
static class FixtureHttp
{
    internal static Task<HttpResponseMessage> SendAsync(HttpClient client,HttpRequestMessage request,CancellationToken cancellation=default)
        =>SendWithDelay(client,request,Task.Delay,cancellation);

    // The delay seam is used only by the component checks. Real fixtures call
    // SendAsync above, which always waits the actual server-specified interval.
    internal static async Task<HttpResponseMessage> SendWithDelay(HttpClient client,HttpRequestMessage request,
        Func<int,CancellationToken,Task> delay,CancellationToken cancellation=default)
    {
        cancellation.ThrowIfCancellationRequested();
        var method=request.Method;var uri=request.RequestUri;var version=request.Version;var policy=request.VersionPolicy;
        var headers=request.Headers.Select(row=>(row.Key,Values:row.Value.ToArray())).ToArray();
        var contentHeaders=request.Content?.Headers.Select(row=>(row.Key,Values:row.Value.ToArray())).ToArray();
        byte[]? body=request.Content==null?null:(await request.Content.ReadAsByteArrayAsync(cancellation)).ToArray();
        var retry=new OnlineHttpRetry();
        while(true)
        {
            cancellation.ThrowIfCancellationRequested();
            int milliseconds;
            {
                using var outbound=new HttpRequestMessage(method,uri){Version=version,VersionPolicy=policy};
                foreach(var header in headers)outbound.Headers.TryAddWithoutValidation(header.Key,header.Values);
                if(body!=null)
                {
                    outbound.Content=new ByteArrayContent(body);
                    foreach(var header in contentHeaders!)outbound.Content.Headers.TryAddWithoutValidation(header.Key,header.Values);
                }
                var response=await client.SendAsync(outbound,cancellation);
                string? retryAfter=null;
                if((int)response.StatusCode==429&&response.Headers.NonValidated.TryGetValues("Retry-After",out var values))
                {
                    var raw=values.Take(2).ToArray();
                    if(raw.Length==1)retryAfter=raw[0];
                }
                if(!retry.TryWait((int)response.StatusCode,retryAfter,out milliseconds))return response;
                response.Dispose();
            }
            await delay(milliseconds,cancellation);
        }
    }
}
