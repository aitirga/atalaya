# Steam draws this dialog itself. Read only the matching window, entirely in memory.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$ae = [System.Windows.Automation.AutomationElement]
$all = [System.Windows.Automation.Condition]::TrueCondition
$steamProcesses = (Get-Process steamwebhelper,steam).Id
Add-Type -AssemblyName System.Drawing
Add-Type 'using System; using System.Runtime.InteropServices; public class ScreenShot {
    [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(long p);
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h,int kind);
    [DllImport("user32.dll")] public static extern bool ScreenToClient(IntPtr h,ref long p);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hwnd,IntPtr hdc,uint nFlags);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd,uint msg,int w,int l); }'
for ($attempt = 0; $attempt -lt 12; $attempt++) {
    Start-Sleep -Milliseconds 400
    $wins = $ae::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children,$all) | Where-Object { $steamProcesses -contains $_.Current.ProcessId }
    $w=$wins | Where-Object {$_.Current.Name -in 'Install','Instalar' -and $_.Current.ClassName -eq 'SDL_app'} | Select-Object -First 1
    if ($w) { break }
}
if (!$w) { exit 1 }
Start-Sleep -Milliseconds 500
$rect=$w.Current.BoundingRectangle
if ($rect.Width -gt 1750 -or $rect.Height -gt 1750) { exit 1 }
$bmp=[System.Drawing.Bitmap]::new([int]$rect.Width,([int]$rect.Height+50))
$g=[System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::FromArgb(34,40,47))
$dc=$g.GetHdc()
$handle = [IntPtr]$w.Current.NativeWindowHandle
if (![ScreenShot]::PrintWindow($handle,$dc,2)) { exit 1 }
$g.ReleaseHdc($dc)
$g.Dispose()
$buf=[IO.MemoryStream]::new()
$large=[System.Drawing.Bitmap]::new($bmp,($bmp.Width*2),($bmp.Height*2))
# White lettering on the blue action button needs more contrast for Windows OCR.
for ($y = [int]($rect.Height*1.72); $y -lt ($large.Height-100); $y++) {
    for ($x = 0; $x -lt $large.Width; $x++) {
        $ink = if ($large.GetPixel($x,$y).R -gt 140) { [Drawing.Color]::White } else { [Drawing.Color]::Black }
        $large.SetPixel($x,$y,$ink)
    }
}
$large.Save($buf,[System.Drawing.Imaging.ImageFormat]::Png)
$large.Dispose()
$bmp.Dispose()
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1 } | Select-Object -First 1)
function Wait-Operation($op,$type){$task=$asTask.MakeGenericMethod($type).Invoke($null,@($op)); $task.GetAwaiter().GetResult()}
$stream=[Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer=[Windows.Storage.Streams.DataWriter]::new($stream)
$writer.WriteBytes($buf.ToArray())
$null=Wait-Operation $writer.StoreAsync() ([uint32])
$stream.Seek(0)
$decoder=Wait-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$software=Wait-Operation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$ocr=Wait-Operation ($engine.RecognizeAsync($software)) ([Windows.Media.Ocr.OcrResult])
$lines = $ocr.Lines
if ($lines.Text -notcontains $env:ATALAYA_GAME_TITLE -or !($lines.Text -match '^INSTALL (TO|EN):?$|^INSTALAR EN:?$')) { exit 1 }
$button = @($lines | Where-Object { $_.Text -in 'Install','Instalar' -and $_.Words[0].BoundingRect.Y -gt $rect.Height*1.72 })
if ($button.Count -ne 1) { exit 1 }
$box = $button[0].Words[0].BoundingRect
if (!($lines | Where-Object { $_.Text -in 'Cancel','Cancelar' -and [Math]::Abs($_.Words[0].BoundingRect.Y - $box.Y) -lt 12 })) { exit 1 }
if ($w.Current.Name -ne $button[0].Text -or $w.Current.BoundingRectangle -ne $rect) { exit 1 }
$x = [int](($box.X + $box.Width/2)/2)
$y = [int](($box.Y + $box.Height/2)/2)
$screenX = [int]($x + $rect.X)
$screenY = [int]($y + $rect.Y)
$target = ([long]$screenY -shl 32) -bor ([long]$screenX -band 0xffffffffL)
# Address the rendering child directly, without moving the pointer or sending global input.
$child = [ScreenShot]::WindowFromPoint($target)
if ([ScreenShot]::GetAncestor($child,2) -ne $handle -or [ScreenShot]::GetForegroundWindow() -ne $handle) { exit 2 }
if (![ScreenShot]::ScreenToClient($child,[ref]$target)) { exit 1 }
$point = [int](($target -band 65535) -bor (($target -shr 32) -shl 16))
[ScreenShot]::PostMessage($child,0x200,0,$point)
[ScreenShot]::PostMessage($child,0x201,1,$point)
[ScreenShot]::PostMessage($child,0x202,0,$point)
