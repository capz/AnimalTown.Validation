using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

internal static class TownLinks
{
    // Imported cards require reciprocal town invitations even when both
    // account holders have already accepted each other's friend requests.
    internal static async Task Link(HttpClient client,string sender,string receiver)
    {
        const string towns="/v1/online/towns";
        async Task<JsonElement> Request(string token,HttpMethod method,string suffix,object? body=null)
        {
            using var request=new HttpRequestMessage(method,towns+suffix);
            request.Headers.Authorization=new AuthenticationHeaderValue("Bearer",token);
            if(body!=null)request.Content=JsonContent.Create(body);
            using var response=await FixtureHttp.SendAsync(client,request);
            response.EnsureSuccessStatusCode();
            return await response.Content.ReadFromJsonAsync<JsonElement>();
        }
        string code=(await Request(receiver,HttpMethod.Get,"")).GetProperty("code").GetString()!;
        await Request(sender,HttpMethod.Post,"",new{code});
        var pending=(await Request(receiver,HttpMethod.Get,"/requests")).GetProperty("towns").EnumerateArray().Single();
        await Request(receiver,HttpMethod.Post,"/requests/"+pending.GetProperty("id").GetGuid()+"/accept",new{});
    }
}
