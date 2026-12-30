"""Windows testleri için gerçek SSH sunucusu (asyncssh). Kiralık makinedeki komutları taklit eder."""
import asyncio
import re
import threading
from datetime import datetime

import asyncssh


class SahteSshd:
    def __init__(self, dizin):
        self.dizin, self.anahtar, self.port, self.bitis = dizin, None, None, "0"
        acildi = threading.Event()

        def calis():
            self.dongu = asyncio.new_event_loop()
            asyncio.set_event_loop(self.dongu)
            self.dongu.run_until_complete(self._ac())
            acildi.set()
            self.dongu.run_forever()
        threading.Thread(target=calis, daemon=True).start()
        assert acildi.wait(20), "SSH sunucusu açılmadı"

    async def _ac(self):
        dis = self

        class Sunucu(asyncssh.SSHServer):
            def begin_auth(self, kullanici):
                return True

            def public_key_auth_supported(self):
                return True

            def validate_public_key(self, kullanici, anahtar):
                return kullanici == "root" and bool(dis.anahtar) and (dis.dizin / "acik").exists() \
                    and anahtar == asyncssh.import_public_key(dis.anahtar)

            def connection_requested(self, hedef, port, *_):
                return dis._tunel if (hedef, port) == ("127.0.0.1", 11434) else False
        s = await asyncssh.create_server(Sunucu, "127.0.0.1", 0, process_factory=self._komut,
                                         server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")])
        self.port = s.get_port()

    async def _tunel(self, oku, yaz):
        try:
            o2, y2 = await asyncio.open_connection("127.0.0.1", int((self.dizin / "ollama_port").read_text()))
        except (OSError, ValueError):
            return yaz.close()

        async def kopya(a, b):
            try:
                while veri := await a.read(65536):
                    b.write(veri)
                    await b.drain()
            except (OSError, asyncssh.Error):
                pass
            b.close()
        await asyncio.gather(kopya(oku, y2), kopya(o2, yaz))

    def _yanit(self, k):
        if "nvidia-smi" in k and "memory.used" in k:
            vram = self.dizin / "vram"
            return f"0, {vram.read_text() if vram.exists() else 1}, 24576, 50, 100\n"
        if k.startswith("date "):
            simdi = datetime.now().strftime("%Y/%m/%d - %H:%M:%S")
            return f"{simdi}\n0\n[GIN] {simdi} | POST /api/chat\n"
        if m := re.search(r"echo (\d+) >\$D/bitis", k):
            self.bitis = m[1]
            return ""
        if k.startswith("D=") and "pgrep" in k:
            return f"{self.bitis}\ntamam\n42\n"
        if k == "cat /root/.bm/durum" or k.endswith("echo tamam"):
            return "tamam\n"
        if "inference compute" in k:
            return 'msg="inference compute" library=CUDA\n'
        return None

    def _komut(self, surec):
        yanit = self._yanit(surec.command or "")
        surec.stdout.write(yanit or "")
        surec.exit(0 if yanit is not None else 127)
