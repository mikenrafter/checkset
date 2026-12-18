"""Bounded stdio LSP transport; caller owns one server for one analyzed set."""
import json
import queue
import subprocess
import threading
import time


class Client:
    def __init__(self, command, root):
        try:
            self.process = subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as error:
            raise RuntimeError(f'Cannot start resolver {command[0]}: {error}') from error
        self.messages = queue.Queue()
        self.sequence = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            stream = self.process.stdout
            while True:
                headers = {}
                while True:
                    line = stream.readline()
                    if not line:
                        raise EOFError('Resolver closed stdout')
                    if line == b'\r\n':
                        break
                    key, value = line.decode().split(':', 1)
                    headers[key.lower()] = value.strip()
                self.messages.put(json.loads(stream.read(int(headers['content-length']))))
        except Exception as error:
            self.messages.put(error)

    def send(self, message):
        body = json.dumps({'jsonrpc': '2.0', **message}).encode()
        self.process.stdin.write(f'Content-Length: {len(body)}\r\n\r\n'.encode() + body)
        self.process.stdin.flush()

    def notify(self, method, params):
        self.send(dict(method=method, params=params))

    def request(self, method, params, timeout=120):
        self.sequence += 1
        identity = self.sequence
        self.send(dict(id=identity, method=method, params=params))
        deadline = time.monotonic() + timeout
        while True:
            try:
                message = self.messages.get(timeout=max(.01, deadline - time.monotonic()))
            except queue.Empty as error:
                raise RuntimeError(f'Resolver timed out: {method}') from error
            if isinstance(message, Exception):
                raise RuntimeError(f'Resolver failed during {method}: {message}')
            if 'method' in message and 'id' in message:
                result = ([{}] * len(message.get('params', {}).get('items', []))
                          if message['method'] == 'workspace/configuration' else None)
                self.send(dict(id=message['id'], result=result))
            elif message.get('id') == identity:
                if 'error' in message:
                    raise RuntimeError(f'Resolver {method}: {message["error"]}')
                return message.get('result')
            if time.monotonic() >= deadline:
                raise RuntimeError(f'Resolver timed out: {method}')

    def close(self):
        try:
            self.request('shutdown', None, timeout=3)
            self.notify('exit', None)
            self.process.wait(timeout=3)
        except Exception:
            self.process.kill()
            self.process.wait()
        finally:
            self.process.stdin.close()
            self.process.stdout.close()
