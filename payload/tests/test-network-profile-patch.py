"""Check SDK-entry coverage, ownership guards and the real TLS cache identity."""
from contextlib import contextmanager
import hashlib
import importlib.util
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def run(root, sdk, builder_path):
    helper = module(root / 'tools/patch-network-profile.py', 'network_profile_patch')
    builder = module(builder_path, 'sdk_tls_builder')
    checks = 0

    @contextmanager
    def fixture():
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)
            for name in ('source', 'include', 'scripts'):
                (target / name).mkdir()
            for name in ('network.c', 'tls.c'):
                shutil.copyfile(sdk / 'source' / name, target / 'source' / name)
            for name in ('dnd_network.h', 'dnd_tls.h', 'dnd_managed.h', 'dnd_tls_config.h', 'dnd_timing.h'):
                shutil.copyfile(sdk / 'include' / name, target / 'include' / name)
            shutil.copyfile(builder_path, target / 'scripts/build_tls.py')
            (target / 'Makefile').write_text('LIBS := -ldndtls\n.PHONY: dnd-tls\ndnd-tls:\n\tpython3 scripts/build_tls.py --config include/dnd_tls_config.h\n')
            (target / 'source/generated_program.c').write_text('#include "dnd_network.h"\nint entry(void){return dnd_net_status();}\n')
            yield target

    def rejected(edit, text):
        nonlocal checks
        with fixture() as target:
            edit(target)
            before = {p: p.read_bytes() for p in target.rglob('*') if p.is_file()}
            try:
                helper.patch(target)
            except SystemExit as error:
                assert text in str(error), str(error)
            else:
                raise AssertionError('Changed SDK contract was accepted: ' + text)
            assert all(p.read_bytes() == value for p, value in before.items())
            checks += 1

    with fixture() as target:
        config_before = (target / 'include/dnd_tls_config.h').read_bytes()
        helper.patch(target)
        generated = (target / 'source/generated_program.c').read_text()
        assert generated.count('#define dnd_net_') == 20
        for name in helper.OPERATIONS:
            assert '#define ' + name + ' animaltown_profile_' + name[4:] in generated
        for name in helper.EXCLUDED:
            assert '#define ' + name + ' ' not in generated
        assert config_before != (target / 'include/dnd_tls_config.h').read_bytes()
        config = (target / 'include/dnd_tls_config.h').read_text()
        assert '#define MBEDTLS_PLATFORM_MEMORY' in config and '#define MBEDTLS_PLATFORM_C' in config
        assert '#define MBEDTLS_PLATFORM_CALLOC_MACRO animaltown_tls_profile_calloc' in config
        assert '#define MBEDTLS_PLATFORM_FREE_MACRO animaltown_tls_profile_free' in config
        tls = (target / 'source/tls.c').read_text()
        assert tls.count('animaltown_tls_profile_malloc((size_t)ca->length+1)') == 1
        assert tls.count('animaltown_tls_profile_free(pem)') == 1
        subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-I' + str(target / 'include'),
                        '-c', str(target / 'source/generated_program.c'), '-o', str(target / 'entry.o')], check=True)
        symbols = subprocess.check_output(['nm', '-u', str(target / 'entry.o')], text=True)
        assert 'animaltown_profile_net_status' in symbols and ' U dnd_net_status' not in symbols
        try:
            helper.patch(target)
        except SystemExit as error:
            assert 'applied twice' in str(error)
        else:
            raise AssertionError('Duplicate patch accepted')
        checks += 10

    def replace(target, path, old, new):
        file = target / path
        text = file.read_text()
        assert old in text
        file.write_text(text.replace(old, new))

    rejected(lambda t: replace(t, 'source/generated_program.c', 'dnd_net_status()', 'dnd_net_unreviewed()'), 'unreviewed network entry')
    rejected(lambda t: replace(t, 'include/dnd_network.h', 'int dnd_net_read(int token,', 'int dnd_net_read(int64_t token,'), 'network ABI changed')
    rejected(lambda t: replace(t, 'include/dnd_network.h', 'int dnd_net_stop(void);', 'int dnd_net_stop(void);\nint dnd_net_added(void);'), 'entry set changed')
    rejected(lambda t: replace(t, 'source/network.c', 'Managed service/application accesses are serialized', 'Changed ownership'), 'serialization contract')
    rejected(lambda t: replace(t, 'source/tls.c', 'static int active(void)', '/* dnd_async_native_begin */\nstatic int active(void)'), 'releases its execution gate')
    rejected(lambda t: replace(t, 'source/tls.c', 'free(pem);', 'free(pem);free(pem);'), 'PEM allocation ownership')
    rejected(lambda t: replace(t, 'include/dnd_tls_config.h', '#define DND_TLS_CONFIG_H', '#define DND_TLS_CONFIG_H\n#define MBEDTLS_PLATFORM_CALLOC_MACRO another'), 'platform allocator configuration')
    rejected(lambda t: replace(t, 'scripts/build_tls.py', 'hashlib.sha256(config.read_bytes()).hexdigest()', '"omitted"'), 'cache does not include')
    rejected(lambda t: replace(t, 'Makefile', '-ldndtls', '-logc'), 'require the SDK online feature')

    # Offline profiling links without any SDK socket/TLS/timer implementation.
    # Reading counters must not pull networking into a networking-disabled app.
    with fixture() as target:
        replace(target, 'Makefile', '-ldndtls', '-logc')
        replace(target, 'source/generated_program.c', 'return dnd_net_status();', 'return 0;')
        helper.patch(target)
        offline = target / 'offline.c'
        offline.write_text('''#include "native-network-profile.h"
#include <assert.h>
static struct {DndArray array;uint32_t words[16];} data;
int main(void){
    data.array.length=16;data.array.element_size=4;
    animaltown_network_profile_window(1);
    assert(animaltown_network_profile_snapshot(&data.array));
    assert(data.words[0]==1&&data.words[1]==9&&data.words[2]==0);
    assert(data.words[3]==0&&data.words[5]==0&&data.words[6]==0);
    assert(animaltown_network_profile_calls()==0&&animaltown_network_profile_longest()==0);
    animaltown_network_profile_window(0);
    assert(animaltown_network_profile_snapshot(&data.array)&&data.words[1]==73);
    return 0;
}
''')
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-I' + str(root / 'tools'), '-I' + str(target / 'include'),
                        str(offline), str(root / 'tools/native-network-profile.c'),
                        '-o', str(target / 'offline')], check=True)
        subprocess.run([str(target / 'offline')], check=True)
        checks += 1

    # Exercise the actual pinned SDK cache implementation with a tiny source
    # library. Changing allocator macros must rebuild an existing archive; an
    # identical config must retain it. This is a cache test, not a TLS session.
    with tempfile.TemporaryDirectory() as temporary:
        target = Path(temporary)
        source = target / 'source'
        (source / 'library').mkdir(parents=True)
        (source / 'include/mbedtls').mkdir(parents=True)
        (source / 'include/mbedtls/ssl.h').write_text('/* cache fixture */\n')
        (source / 'library/allocation.c').write_text('#include MBEDTLS_CONFIG_FILE\nvoid *fixture_allocate(void){return MBEDTLS_PLATFORM_CALLOC_MACRO(2,3);}\n')
        config = target / 'fixture_config.h'
        def configuration(name):
            return '#include <stddef.h>\nvoid *' + name + '(size_t,size_t);\n#define MBEDTLS_PLATFORM_CALLOC_MACRO ' + name + '\n'
        config.write_text(configuration('first_allocator'))
        output = target / 'build'
        builder.build(output, 'cc', 'ar', '-O0', config, source)
        archive = output / 'libdndtls.a'
        first_hash = hashlib.sha256(archive.read_bytes()).hexdigest()
        first_time = archive.stat().st_mtime_ns
        first_stamp = (output / 'configuration.json').read_text()
        assert 'first_allocator' in subprocess.check_output(['nm', '-u', str(archive)], text=True)
        builder.build(output, 'cc', 'ar', '-O0', config, source)
        assert archive.stat().st_mtime_ns == first_time
        config.write_text(configuration('second_allocator'))
        builder.build(output, 'cc', 'ar', '-O0', config, source)
        assert hashlib.sha256(archive.read_bytes()).hexdigest() != first_hash
        assert (output / 'configuration.json').read_text() != first_stamp
        assert 'second_allocator' in subprocess.check_output(['nm', '-u', str(archive)], text=True)
        checks += 5
    print(f'Network profile binding/cache checks passed: {checks}', flush=True)

    # Real SDK TLS configuration/handshake/free operations exercise every
    # allocation hook against the actual pinned mbedTLS build. The peer and CA
    # exist only inside this host fixture; production trust checks stay intact.
    with fixture() as target:
        shutil.copytree(sdk / 'include', target / 'include', dirs_exist_ok=True)
        for name in ('network_posix.c', 'timing.c'):
            shutil.copyfile(sdk / 'source' / name, target / 'source' / name)
        helper.patch(target)
        output = root / 'out/network-profile-host-tls'
        builder.build(output, 'cc', 'ar', '-O1 -ffunction-sections -fdata-sections',
                      target / 'include/dnd_tls_config.h')
        executable = target / 'tls-lifecycle'
        subprocess.run(['cc', '-std=c11', '-O1', '-Wall', '-Wextra', '-Werror',
                        '-ffunction-sections', '-fdata-sections', '-DDND_TLS',
                        '-I' + str(target / 'include'),
                        '-I' + str(root / 'tools'),
                        '-I' + str(output / 'source/include'),
                        str(Path(__file__).with_name('native-network-profile-tls.c')),
                        *(str(target / 'source' / name) for name in
                          ('animaltown_network_profile.c', 'network.c', 'network_posix.c', 'tls.c', 'timing.c')),
                        str(output / 'libdndtls.a'), '-Wl,--gc-sections', '-lm', '-o', str(executable)], check=True)
        certificate = target / 'certificate.pem'
        key = target / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
                        '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                        '-keyout', str(key), '-out', str(certificate)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certificate, key)
        errors = []
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(15)
            port = listener.getsockname()[1]
            def serve():
                try:
                    with listener.accept()[0] as raw:
                        raw.settimeout(15)
                        with context.wrap_socket(raw, server_side=True) as peer:
                            message = b''
                            while len(message) < 4:
                                part = peer.recv(4 - len(message))
                                assert part, 'TLS fixture peer closed early'
                                message += part
                            assert message == b'ping'
                            peer.sendall(b'pong')
                except Exception as error:
                    errors.append(error)
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            subprocess.run([str(executable), str(certificate), str(port)], check=True, timeout=20)
            thread.join(16)
            assert not thread.is_alive() and not errors, repr(errors)


if __name__ == '__main__':
    assert len(sys.argv) == 4, 'source-root sdk-native-root pinned-sdk-build_tls.py'
    run(*(Path(argument).resolve() for argument in sys.argv[1:]))
