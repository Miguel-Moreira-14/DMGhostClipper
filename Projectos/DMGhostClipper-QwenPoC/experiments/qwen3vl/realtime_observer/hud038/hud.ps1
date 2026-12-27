# One in-memory worker per active observation, input is image bytes only.
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Drawing
Add-Type -Path (Join-Path $PSScriptRoot 'HudScan.cs') -ReferencedAssemblies System.Drawing
$scan=[HudScan]::new()
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.DataWriter,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new("en-US"))
if (!$engine) {$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()}
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
 $_.Name -eq "AsTask" -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
function Read-Operation($op,$type) {
 $method.MakeGenericMethod($type).Invoke($null,@($op)).GetAwaiter().GetResult()
}
function Read-Hud($image,$encoded=$null) {
 $bytes=[IO.MemoryStream]::new()
 $stream=[Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
 $writer=[Windows.Storage.Streams.DataWriter]::new($stream)
 $bitmap=$null
 try {
  if ($null -eq $encoded) {
   $image.Save($bytes,[Drawing.Imaging.ImageFormat]::Png)
   $encoded=$bytes.ToArray()
  }
  $writer.WriteBytes($encoded)
  $null=Read-Operation ($writer.StoreAsync()) ([uint32])
  $null=$writer.DetachStream()
  $stream.Seek(0)
  $d=Read-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $bitmap=Read-Operation ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $ocr=Read-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
  foreach($line in $ocr.Lines) {
   foreach($word in $line.Words) {
    $r=$word.BoundingRect
    @{t=$word.Text;x=$r.X/$image.Width;y=$r.Y/$image.Height;w=$r.Width/$image.Width;h=$r.Height/$image.Height}
   }
  }
 } finally {
  if($bitmap){$bitmap.Dispose()}
  $writer.Dispose()
  $stream.Dispose()
  $bytes.Dispose()
 }
}
# Return just two 24-bit HUD strips, never the full source, for glyph checks.
function Get-Strip($image,$x,$y,$height) {
 $rect=[Drawing.Rectangle]::new($x,$y,100,$height)
 $format=[Drawing.Imaging.PixelFormat]::Format24bppRgb
 $locked=$image.LockBits($rect,[Drawing.Imaging.ImageLockMode]::ReadOnly,$format)
 try {
  $bytes=[byte[]]::new(300*$height)
  for($row=0;$row -lt $height;$row++){
   [Runtime.InteropServices.Marshal]::Copy([IntPtr]::Add($locked.Scan0,($row*$locked.Stride)),$bytes,($row*300),300)
  }
  [Convert]::ToBase64String($bytes)
 } finally {$image.UnlockBits($locked)}
}
function Get-HudSample($line) {
 $src=[IO.MemoryStream]::new([Convert]::FromBase64String($line))
 $img=[Drawing.Bitmap]::new($src)
 $cw=[int]($img.Width*0.48)
 $ch=[int](0.09*$img.Height)
 $wide=($img.Width -eq 1920 -and $img.Height -eq 1080)
 $counter=$null
 $banner=$null
 $skull=$null
 if($wide) {
  $cw=480
  $ch=144
  $banner=Get-Strip $img 910 880 20
  $toast=Get-Strip $img 910 890 24
  $counter=Get-Strip $img 1792 40 60
  # The white Warzone skull uses different coordinates from the cyan counter.
  $skull=Get-Strip $img 1814 40 60
 }
 $crop=[Drawing.Bitmap]::new($cw,(2*$ch))
 $g=[Drawing.Graphics]::FromImage($crop)
 $attr=[Drawing.Imaging.ImageAttributes]::new()
 $out=[IO.MemoryStream]::new()
 try {
  $w=$img.Width
  $h=$img.Height
  $y=if($h -gt $w){0.876}else{0.82}
  $x=0.38
  $rw=0.24
  $rh=0.045
  if($wide) {
   $x=900/1920
   $y=876/1080
   $rw=120/1920
   $rh=44/1080
  }
  $timer=[Diagnostics.Stopwatch]::StartNew()
  $adaptive=$null
  $scan.Find($img)
  if($scan.Scale) {
   $s=$scan.Scale
   $adaptive=@{x=$scan.X;y=$scan.Y;scale=$s;tracked=$scan.Tracked;score=$scan.Score;strip=$scan.Strip;cyan=@($scan.CyanX,$scan.CyanY)}
   if(!$wide -or $scan.Score -ge .54) {
    $x=($scan.X-6*$s)/$w
    $y=($scan.Y-$s)/$h
    $rw=9*$s/$w
    $rh=2*$s/$h
   } else { $adaptive=$null }
  }
  $locMs=$timer.Elapsed.TotalMilliseconds
  $g.InterpolationMode='HighQualityBicubic'
  $matrix=[Drawing.Imaging.ColorMatrix]::new()
  foreach($i in 0..2){$matrix[0,$i]=-2.5;$matrix[1,$i]=0.5;$matrix[2,$i]=0.5;$matrix[4,$i]=1.7}
  foreach($i in 0,1) {
   if($i){$attr.SetColorMatrix($matrix)}
   $g.DrawImage($img,[Drawing.Rectangle]::new(0,($i*$ch),$cw,$ch),[int]($x*$w),[int]($y*$h),[int]($rw*$w),[int]($rh*$h),[Drawing.GraphicsUnit]::Pixel,$attr)
  }
  $crop.Save($out,[Drawing.Imaging.ImageFormat]::Png)
  $words=@(Read-Hud $crop)
  $alternate=$crop.Clone([Drawing.Rectangle]::new(0,$ch,$cw,$ch),$crop.PixelFormat)
  try {
   $scaled=[Drawing.Bitmap]::new($alternate,[int]($cw*1.25),[int]($ch*1.25))
   try {$extra=@(Read-Hud $scaled)} finally {$scaled.Dispose()}
  } finally {$alternate.Dispose()}
  # White lettering on a translucent red panel. Isolate light strokes via green.
  $white=[Drawing.Bitmap]::new($cw,$ch)
  $wg=[Drawing.Graphics]::FromImage($white)
  try {
   $wg.InterpolationMode='HighQualityBicubic'
   foreach($i in 0..2){$matrix[0,$i]=0;$matrix[1,$i]=-3.2;$matrix[2,$i]=0;$matrix[4,$i]=2.15}
   $attr.SetColorMatrix($matrix)
   $wg.DrawImage($img,[Drawing.Rectangle]::new(0,0,$cw,$ch),[int]($x*$w),[int]($y*$h),[int]($rw*$w),[int]($rh*$h),[Drawing.GraphicsUnit]::Pixel,$attr)
   $lightWords=@(Read-Hud $white)
   if ($h -gt $w -and !$adaptive) {
    $early=(@($lightWords.t)+@($words.t)) -join ' '
    if ($early -match '\b[1-9]\d{0,2}\s*(ST|ND|RD|TH)\b' -and $early -notmatch 'K[I1L]LL') {
     [Console]::WriteLine('FRAGMENT')
    }
   }
   $contrastWords=@()
   if($h -gt $w) {
    $rect=[Drawing.Rectangle]::new([int](.24*$cw),[int](.04*$ch),[int](.52*$cw),[int](.40*$ch))
    $label=$white.Clone($rect,$white.PixelFormat)
    try {$contrastWords=@(Read-Hud $label)} finally {$label.Dispose()}
   }
  } finally {$wg.Dispose();$white.Dispose()}
  # Isolate the central label from inventory text and the interaction prompt.
  $tightWords=@()
  if($h -gt $w) {
   $rect=[Drawing.Rectangle]::new([int](.22*$cw),[int](.025*$ch),[int](.56*$cw),[int](.45*$ch))
   $band=$crop.Clone($rect,$crop.PixelFormat)
   try {
    $zoom=[Drawing.Bitmap]::new($band,($rect.Width*2),($rect.Height*2))
    try {$tightWords=@(Read-Hud $zoom)} finally {$zoom.Dispose()}
   } finally {$band.Dispose()}
  }
  # A slashed digit can look closed at one aspect ratio. Keep all
  # variants in the same frame and separate the text between passes.
  $tokens=@($lightWords.t)+@($words.t)+@($tightWords.t)+@($contrastWords.t)
  if ($h -gt $w -and !$adaptive -and ($tokens -join ' ') -match 'K[I1L]LL') {
   $rect=[Drawing.Rectangle]::new([int](.225*$cw),0,[int](.55*$cw),[int](.49*$ch))
   $band=$crop.Clone($rect,$crop.PixelFormat)
   try {
    foreach ($ratio in 1.15,1.4) {
     $zoom=[Drawing.Bitmap]::new($band,[int]($ratio*$rect.Width),$rect.Height)
     try {
      $extra+=@{t='|'}
      $extra+=@(Read-Hud $zoom)
     } finally {$zoom.Dispose()}
    }
   } finally {$band.Dispose()}
  }
  # Reuse the received image rather than PNG-encoding every full frame.
  $full=@(Read-Hud $img $src.ToArray())
  $light=0
  foreach($a in 1..8){foreach($b in 1..6){$light+=$img.GetPixel([int]($w*$a/9),[int]($h*$b/7)).GetBrightness()}}
  foreach($v in $words){
   $v.variant=[int]($v.y -ge 0.5)
   $v.x=$x+$v.x*$rw
   $v.y=$y+(2*$v.y-$v.variant)*$rh
   $v.w*=$rw
   $v.h*=2*$rh
  }
  @{toast=$toast;skull=$skull;adaptive=$adaptive;locMs=$locMs;ocrMs=($timer.Elapsed.TotalMilliseconds-$locMs);counter=$counter;banner=$banner;width=$w;height=$h;valid=($light -gt 0.03);words=$words;extra=$extra;white=$lightWords;tight=$tightWords;contrast=$contrastWords;full=$full;crop=[Convert]::ToBase64String($out.ToArray());language=$engine.RecognizerLanguage.LanguageTag}
 } finally {
  $out.Dispose()
  $attr.Dispose()
  $g.Dispose()
  $crop.Dispose()
  $img.Dispose()
  $src.Dispose()
 }
}
while($line=[Console]::ReadLine()){
 try {[Console]::WriteLine(((Get-HudSample $line) | ConvertTo-Json -Compress -Depth 6))}
 catch {[Console]::WriteLine('{"error":true}')}
}
