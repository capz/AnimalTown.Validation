"""Build a disposable Dolphin card from bounded profile-fixture records.

The formatted template is read-only. Existing output files are never replaced.
This does not touch any card mounted by the game or a real console.
"""
import argparse
from pathlib import Path
import struct
import zlib

parser=argparse.ArgumentParser()
parser.add_argument('template',type=Path)
parser.add_argument('records',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--online-target',action='store_true',help='Include private credentials from disposable target fixtures; never publish the resulting card')
parser.add_argument('--resource-target',action='store_true',help='Include the exact public debug/video preferences of the matched resource fixture')
args=parser.parse_args()
if args.output.exists():raise FileExistsError(args.output)
card=bytearray(args.template.read_bytes());sector=8192;blocks=len(card)//sector
if len(card)%sector or not 64<=blocks<=2048:raise ValueError('Expected a formatted GameCube raw-card template')
review_banks={'AnimalTown-Online0','AnimalTown-Online1'}
private_banks={'AnimalTown-Link0','AnimalTown-Link1','AnimalTown-Service'} if args.online_target else set()
preferences={'AnimalTown-Debug','AnimalTown-Video'} if args.resource_target else set()
files=sorted(p for p in args.records.iterdir() if (p.name.startswith('AT-') or p.name in review_banks or p.name in private_banks or p.name in preferences) and p.is_file())
if args.resource_target and not preferences.issubset({p.name for p in files}):raise ValueError('Matched resource preferences are missing')
if not files or len(files)>127:raise ValueError('No fixture records, or too many files')
def put16(data,at,value):struct.pack_into('>H',data,at,value)
def checksum(data,start,end):
    words=struct.unpack('>'+str((end-start)//2)+'H',data[start:end])
    a=sum(words)&65535;b=sum(word^65535 for word in words)&65535
    return (0 if a==65535 else a,0 if b==65535 else b)
directory=bytearray(b'\xff'*sector);bat=bytearray(sector);cursor=5
for index,path in enumerate(files):
    payload=path.read_bytes()
    if path.name in review_banks:
        # Only an inactive, checksummed test journal is accepted. This utility
        # never injects credentials or a pending real card return.
        if len(payload)!=512 or struct.unpack_from('<I',payload)[0]!=0x31564e4f or struct.unpack_from('<I',payload,8)[0]!=0 or zlib.crc32(payload[:-4])!=struct.unpack_from('<I',payload,508)[0]:
            raise ValueError('Expected a valid Ready-only review fixture: '+path.name)
    elif path.name in private_banks:
        valid=(len(payload)==256 and payload[0]==1 and 9<=payload[1]<=71) if path.name=='AnimalTown-Service' else (len(payload)==284 and struct.unpack_from('<I',payload)[0]==0x314b4e4c and struct.unpack_from('<I',payload,4)[0]>0 and struct.unpack_from('<I',payload,8)[0]>0)
        if not valid or zlib.crc32(payload[:-4])!=struct.unpack_from('<I',payload,len(payload)-4)[0]:raise ValueError('Invalid private target record')
    elif path.name in preferences:
        # Compare to the exact production encodings requested by this fixture.
        # No preview, AI, RTC or other developer setting can be smuggled in.
        def encoded(prefix,length,values):
            data=bytearray(length);data[:4]=prefix
            for index,value in values.items():data[index]=value
            value=2166136261
            for item in data[:-4]:value=((value^item)*16777619)&0xffffffff
            struct.pack_into('<I',data,length-4,value);return bytes(data)
        expected=encoded(b'ATO\x03',16,{6:1,7:1}) if path.name=='AnimalTown-Video' else encoded(b'ATD\x07',44,{5:1,8:1,9:1,10:1,11:1,12:2,16:1,17:1,24:100,26:1,31:10,32:3})
        if payload!=expected:raise ValueError('Resource preferences differ from their exact production defaults: '+path.name)
    elif payload[:4]!=b'ATSP' or not 32<=len(payload)<=4*1024*1024:raise ValueError('Invalid fixture record: '+path.name)
    data=bytearray(96);data[:8]=b'DNDSAVE1';struct.pack_into('>II',data,8,len(payload),96)
    data[32:42]=b'AnimalTown';comment=b'Shared town test fixture';data[64:64+len(comment)]=comment;data.extend(payload)
    count=(len(data)+sector-1)//sector;data.extend(bytes(count*sector-len(data)))
    if cursor+count>blocks:raise ValueError('Fixture does not fit the template')
    entry=bytearray(b'\xff'*64);entry[:8]=b'AMTE01\xff\x00';name=path.name.encode('ascii')
    if len(name)>31:raise ValueError('Fixture filename exceeds card limits')
    entry[8:40]=name+bytes(32-len(name));struct.pack_into('>IIHHBBHHHI',entry,40,0,0xffffffff,0,0,4,0,cursor,count,0xffff,32)
    directory[index*64:(index+1)*64]=entry
    for part in range(count):put16(bat,10+(cursor+part-5)*2,65535 if part==count-1 else cursor+part+1)
    card[cursor*sector:(cursor+count)*sector]=data;cursor+=count
for number in (1,2):
    put16(directory,0x1ffa,number);a,b=checksum(directory,0,0x1ffc);put16(directory,0x1ffc,a);put16(directory,0x1ffe,b)
    card[number*sector:(number+1)*sector]=directory
for number in (3,4):
    put16(bat,4,number-2);put16(bat,6,blocks-cursor);put16(bat,8,cursor-1)
    a,b=checksum(bat,4,sector);put16(bat,0,a);put16(bat,2,b)
    card[number*sector:(number+1)*sector]=bat
args.output.parent.mkdir(parents=True,exist_ok=True)
with args.output.open('xb') as output:output.write(card)
if args.online_target:args.output.chmod(0o600)
print(f'{args.output}: {len(files)} fixture files, {cursor-5} data blocks; template preserved')
