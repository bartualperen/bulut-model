"""Gerçek ssh ve geçici bir yerel sshd ile: anahtar, komut ve tünel seçenekleri gerçekten çalışıyor mu?"""
import getpass
import os
import shutil
import socket
import subprocess
import threading
import time

import pytest
from conftest import bekle

from bulut_model import uzak

SSHD = shutil.which("sshd", path="/usr/sbin:/usr/bin")


def bos_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.skipif(not SSHD, reason="sshd yok")
def test_komut_ve_tunel(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "s"))
    monkeypatch.setattr(uzak, "KULLANICI", getpass.getuser())
    (tmp_path / "yetkili").write_text(uzak.anahtar_uret() + "\n")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / "host")], check=True)
    port, hedef, yerel = bos_port(), socket.create_server(("127.0.0.1", 0)), bos_port()
    (tmp_path / "conf").write_text(
        f"ListenAddress 127.0.0.1:{port}\nHostKey {tmp_path}/host\nAuthorizedKeysFile {tmp_path}/yetkili\n"
        f"UsePAM no\nStrictModes no\nPasswordAuthentication no\nPidFile none\n")
    sshd = subprocess.Popen([SSHD, "-D", "-f", str(tmp_path / "conf")], stderr=subprocess.DEVNULL)
    tunel = None
    try:
        adres = ("127.0.0.1", port)
        assert bekle(lambda: uzak.calistir("x", adres, "echo tamam") == "tamam\n", 10)
        assert uzak.calistir("x", adres, "exit 3") is None
        komut = [k.replace(":127.0.0.1:11434", f":127.0.0.1:{hedef.getsockname()[1]}")
                 for k in uzak.tunel_komutu("x", adres, yerel)]
        tunel = subprocess.Popen(komut, stdin=subprocess.DEVNULL)

        def yanitla():
            c, _ = hedef.accept()
            c.sendall(b"uzak")
            c.close()
        threading.Thread(target=yanitla, daemon=True).start()
        veri = b""
        son = time.time() + 10
        while not veri and time.time() < son:
            try:
                with socket.create_connection(("127.0.0.1", yerel), 2) as s:
                    veri = s.recv(10)
            except OSError:
                time.sleep(0.1)
        assert veri == b"uzak"
        # Yabancı anahtar reddedilir
        os.unlink(tmp_path / "yetkili")
        assert uzak.calistir("x", adres, "echo tamam") is None
    finally:
        for p in (tunel, sshd):
            if p:
                p.terminate()
                p.wait()
        hedef.close()
