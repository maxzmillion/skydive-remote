"""Optional local OCR using the installed Windows language pack. No camera or network."""
import base64
import io
import os
from pathlib import Path
import subprocess
import threading

from PIL import Image

# This code is constant. Only a bounded PNG travels via standard input. The reply
# is returned as data and is never interpreted as a command or HTML.
_SCRIPT = r"""$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]
$wait=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1' } | Select-Object -First 1
function Resolve-WindowsTask($operation,[type]$returnType) {
 $t=$wait.MakeGenericMethod($returnType).Invoke($null,@($operation))
 $t.GetAwaiter().GetResult()
}
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw 'Unavailable OCR' }
$bytes=[Convert]::FromBase64String([Console]::ReadLine())
$stream=[Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer=[Windows.Storage.Streams.DataWriter]::new($stream)
$writer.WriteBytes($bytes)
$null=Resolve-WindowsTask $writer.StoreAsync() ([uint32])
$null=$writer.DetachStream()
$stream.Seek(0)
$decoder=Resolve-WindowsTask ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap=Resolve-WindowsTask ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result=Resolve-WindowsTask ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
[Console]::WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($result.Lines.Text -join [char]10))))"""


class Reader:
    def __init__(self):
        self._closed = False
        self._worker = None
        self._guard = threading.Lock()

    def read(self, image):
        if os.name!="nt" or not (0<image.width<=1600 and 0<image.height<=840):
            return ""
        path=Path(os.environ["SystemRoot"])/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
        buf=io.BytesIO()
        image.convert("RGB").resize((image.width*2,image.height*2),Image.Resampling.LANCZOS).save(buf,"PNG")
        payload=base64.b64encode(buf.getvalue())+b"\n"
        with self._guard:
            if self._closed or self._worker is not None:return ""
            self._worker=p=subprocess.Popen([str(path),"-NoLogo","-NoProfile","-NonInteractive","-Command",_SCRIPT],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                cwd=path.parent,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            try:result,_=p.communicate(payload,timeout=6)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
                return ""
            if p.returncode or self._closed or len(result)>65536:return ""
            return base64.b64decode(result.strip(),validate=True).decode("utf-8").strip()
        finally:
            with self._guard:self._worker=None

    def close(self):
        with self._guard:
            self._closed=True
            if self._worker is not None and self._worker.poll() is None:
                try:self._worker.terminate()
                except OSError:pass
