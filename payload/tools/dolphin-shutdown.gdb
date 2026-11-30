set pagination off
set confirm off
set print frame-arguments none
set print entry-values no
set print thread-events off
handle SIGTERM nostop noprint pass
handle SIGPIPE nostop noprint pass
handle SIGSEGV stop print pass
handle SIGABRT stop print pass
python
last_signal = None
def record_stop(event):
    global last_signal
    last_signal = event.stop_signal if isinstance(event, gdb.SignalEvent) else None

def stack(thread, limit):
    try:
        thread.switch()
        return gdb.execute("bt 12", to_string=True)[:limit]
    except gdb.error as error:
        return "Stack unavailable: " + type(error).__name__ + "\n"

connected = False
try:
    inferior = gdb.selected_inferior()
    if not inferior.pid:
        raise gdb.GdbError("Shutdown debugger did not attach")
    gdb.events.stop.connect(record_stop)
    connected = True
    fault = None
    stops = 0
    continuation = ""
    print("ANIMALTOWN HOST SHUTDOWN TRACE READY", flush=True)
    while inferior.pid:
        last_signal = None
        # The original signal is delivered. A JIT-handled fault may recover;
        # keep observing until the actual child exits, retaining only the last stop.
        continuation = gdb.execute("continue", to_string=True)[-2048:]
        if not inferior.pid:
            break
        if last_signal not in ("SIGSEGV", "SIGABRT"):
            continue
        stops += 1
        stopped = gdb.selected_thread()
        fault_stack = stack(stopped, 4096)
        threads = []
        for thread in inferior.threads()[:64]:
            threads.append("ANIMALTOWN HOST SHUTDOWN THREAD " + str(thread.num) + "\n" + stack(thread, 1024))
        stopped.switch()
        fault = (last_signal, stopped.num, fault_stack, "".join(threads))
    print(continuation, end="", flush=True)
    if fault is not None:
        name, thread, fault_stack, threads = fault
        print("ANIMALTOWN HOST SHUTDOWN SIGNAL " + name + " STOPS " + str(stops), flush=True)
        print("ANIMALTOWN HOST SHUTDOWN STOPPED THREAD " + str(thread), flush=True)
        print(fault_stack, end="", flush=True)
        print(threads, end="", flush=True)
        # Keep the faulting thread in the retained tail of the bounded report.
        print("ANIMALTOWN HOST SHUTDOWN LAST FAULT THREAD " + str(thread), flush=True)
        print(fault_stack, end="", flush=True)
except gdb.error as error:
    print("ANIMALTOWN HOST SHUTDOWN TRACE ERROR " + type(error).__name__, flush=True)
finally:
    if connected:
        gdb.events.stop.disconnect(record_stop)
end
