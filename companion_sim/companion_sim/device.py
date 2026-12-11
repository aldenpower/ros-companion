import math
import os
import select
import threading
import tty

from .model import Companion

DEFAULT_PATH = '/tmp/companion_tty'
VERSION = 'companion-sword 1'
MAX_LINE = 64              # bytes; longer lines are discarded with an error


def handle_line(comp: Companion, line: str, now: float) -> str:
    """Answer one request line (without its line ending). No I/O here."""
    words = line.split()
    if not words:
        return 'err empty line'
    cmd, args = words[0], words[1:]
    if cmd == 'p' and not args:
        return f'ok {VERSION}'
    if cmd == 'r' and not args:
        return f'r {comp.sword.position:.4f} {comp.sword.velocity:.4f}'
    if cmd == 's' and 1 <= len(args) <= 2:
        try:
            values = [float(a) for a in args]
        except ValueError:
            return 'err bad number'
        if not all(math.isfinite(v) for v in values):
            return 'err bad number'
        angle = values[0]
        speed = values[1] if len(values) == 2 else math.inf
        if speed <= 0:
            return 'err speed must be > 0'
        if not comp.host_sword(angle, now, speed):
            return f'err limit {comp.sword.lower:.3f} {comp.sword.upper:.3f}'
        return 'ok'
    if cmd in ('p', 'r', 's'):
        return f'err wrong arguments for {cmd}'
    return 'err unknown command'


class DevicePort:
    """Serve the protocol on a pty, from a thread of its own.

    lock guards comp (the node's model lock); clock gives `now` in the same
    time base the model uses.
    """

    def __init__(self, comp, lock, clock, path=DEFAULT_PATH, log=print):
        self.comp, self.lock, self.clock, self.log = comp, lock, clock, log
        self.path = path
        self.master, self.slave = os.openpty()
        # Raw, like a real serial port: no echo, no line editing, no
        # newline translation. (With echo on, our own replies would come
        # back to us as input.) Clients may set their own modes.
        tty.setraw(self.slave)
        # Never block on a client that doesn't read its replies: when the
        # line's buffer is full, replies are dropped (see _reply).
        os.set_blocking(self.master, False)
        # We keep the slave end open too: then a client closing the port
        # does not leave us reading errors, and the next one can connect.
        self.slave_name = os.ttyname(self.slave)
        if os.path.islink(path):
            os.unlink(path)                   # a stale link from a past run
        os.symlink(self.slave_name, path)
        self._wake_r, self._wake_w = os.pipe()
        self._thread = threading.Thread(target=self._serve, daemon=True,
                                        name='device-port')
        self._thread.start()

    def _serve(self):
        buf = b''
        while True:
            ready, _, _ = select.select([self.master, self._wake_r], [], [])
            if self._wake_r in ready:
                return
            try:
                data = os.read(self.master, 1024)
            except BlockingIOError:
                continue
            except OSError:
                return
            buf += data
            while True:
                end = min((i for i in (buf.find(b'\n'), buf.find(b'\r')) if i >= 0),
                          default=-1)
                if end < 0:
                    break
                raw, buf = buf[:end], buf[end + 1:]
                if not raw.strip():
                    continue                  # the \n of a \r\n, or a blank line
                self._reply(self._answer(raw))
            if len(buf) > MAX_LINE:
                buf = b''
                self._reply('err line too long')

    def _answer(self, raw):
        try:
            line = raw.decode('ascii')
        except UnicodeDecodeError:
            return 'err not ascii'
        with self.lock:
            return handle_line(self.comp, line, self.clock())

    def _reply(self, text):
        try:
            os.write(self.master, (text + '\n').encode('ascii'))
        except BlockingIOError:
            pass         # nobody is reading: like a UART, overflow is lost

    def close(self):
        os.write(self._wake_w, b'x')
        self._thread.join(timeout=1.0)
        if os.path.islink(self.path) and os.readlink(self.path) == self.slave_name:
            os.unlink(self.path)
        for fd in (self.master, self.slave, self._wake_r, self._wake_w):
            os.close(fd)
