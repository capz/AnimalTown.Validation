using System.Text.RegularExpressions;

internal static class PairingFailureChecks
{
    internal static void Run(Action<bool,string> check)
    {
        const string prefix="ANIMALTOWN ONLINE LINK FAILURE code ";
        const string privateText="https://private.example/link?secret=private-token\r\nAuthorization: private-value";
        var known=new IOException("TLS handshake or certificate verification failed.",new Exception(privateText));
        known.Data["request"]=privateText;
        check(OnlinePairingFailure.Describe(known)==prefix+"2","A recognized SDK TLS failure emits its fixed category without nested request details");
        check(OnlinePairingFailure.Describe(new IOException("HTTP streamed body exceeds limit."))==prefix+"7"&&
            OnlinePairingFailure.Describe(new IOException("HTTP body exceeds buffer limit; use streaming."))==prefix+"6",
            "Declared/streamed limits remain distinct from buffered-body failures without inventing an HTTP status");
        var unknown=new Exception[]{
            new IOException(privateText),
            new IOException("TLS handshake or certificate verification failed. "+privateText),
            new IOException("TLS handshake or certificate verification failed.\n"+privateText),
            new IOException("tls handshake or certificate verification failed."),
            new IOException(new string('x',32768)+privateText),
            new IOException(privateText,known),
            new InvalidOperationException(known.Message),
            new FormatException(privateText),new OperationCanceledException(privateText)
        };
        foreach(var error in unknown)
        {
            string before=error.Message;string diagnostic=OnlinePairingFailure.Describe(error);
            check(diagnostic==prefix+"0"&&Regex.IsMatch(diagnostic,"^ANIMALTOWN ONLINE LINK FAILURE code [0-8]$"),
                "Unknown, decorated or non-I/O failures produce only the fixed unknown category");
            check(error.Message==before&&!diagnostic.Contains("private")&&!diagnostic.Contains('\r')&&!diagnostic.Contains('\n'),
                "Diagnostics neither mutate the exception nor expose endpoints, credentials or injected log lines");
        }
        check(OnlinePairingFailure.Describe(known)==prefix+"2","Unknown failures cannot alter a later recognized category");
    }
}
