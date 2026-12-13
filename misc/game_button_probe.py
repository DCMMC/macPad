"""Send a finite ABI-10 game click burst to one explicitly selected window.

Run on the iPad. This tests transport and application receipt, not physical
hardware or a weapon's firing rate. Always pair with real endpoint logs and
visible output. The final release is sent even if the trial is interrupted.
"""
import argparse
import json
import socket
import time
from host_input_matrix import RECORD, record, uptime


def game_record(mask, sequence, args):
    values = list(RECORD.unpack(record(28, sequence, args.pid, args.window,
        args.width, args.height, args.width / 2, args.height / 2,
        contact=0x47414D45, source=args.source)))
    values[1] = 10
    values[14] = mask  # buttons; the next field is altitude
    return RECORD.pack(*values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pid', required=True, type=int)
    parser.add_argument('--window', required=True, type=int)
    parser.add_argument('--width', required=True, type=int)
    parser.add_argument('--height', required=True, type=int)
    parser.add_argument('--source', type=int, choices=(1, 3), default=3)
    parser.add_argument('--clicks', type=int, default=12)
    parser.add_argument('--hz', type=float, default=8)
    parser.add_argument('--duty', type=float, default=0.4)
    parser.add_argument('--socket', default='/var/mnt/rootfs/private/tmp/macws_host_input.sock')
    args = parser.parse_args()
    if (args.pid <= 1 or not 0 < args.window <= 0x7fffffff or
        not 1 <= args.width <= 16384 or not 1 <= args.height <= 16384 or
        not 1 <= args.clicks <= 120 or not 0.5 <= args.hz <= 30 or
        not 0.05 <= args.duty <= 0.95):
        parser.error('invalid exact route, dimensions or bounded click rate')
    sent = 0
    start = uptime()
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(0.25)
        sock.connect(args.socket)
        try:
            for i in range(args.clicks):
                for mask, deadline in ((1, start+i/args.hz),
                                       (0, start+(i+args.duty)/args.hz)):
                    remaining = deadline - uptime()
                    if remaining > 0: time.sleep(remaining)
                    sock.sendall(game_record(mask, sent+1, args));sent += 1
        finally:
            sock.sendall(game_record(0, sent+1, args))
    print(json.dumps({'pid':args.pid,'window':args.window,'source':args.source,
        'clicks':args.clicks,'hz':args.hz,'sent_edges':sent,
        'elapsed_seconds':round(uptime()-start,3),'final_release':True}))


if __name__=='__main__': main()
