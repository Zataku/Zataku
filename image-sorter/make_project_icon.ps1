param([string]$Out, [string]$Preview)
# Original icon: a gold folder with a photo and a check mark on a red rounded tile.
Add-Type -AssemblyName System.Drawing

function RoundRect([float]$x, [float]$y, [float]$w, [float]$h, [float]$r) {
    $p = New-Object Drawing.Drawing2D.GraphicsPath
    $d = $r * 2
    $p.AddArc($x, $y, $d, $d, 180, 90); $p.AddArc($x + $w - $d, $y, $d, $d, 270, 90)
    $p.AddArc($x + $w - $d, $y + $h - $d, $d, $d, 0, 90); $p.AddArc($x, $y + $h - $d, $d, $d, 90, 90)
    $p.CloseFigure(); return $p
}

function Draw-Icon([int]$S) {
    $bmp = New-Object Drawing.Bitmap $S, $S
    $g = [Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'; $g.Clear([Drawing.Color]::Transparent)
    $k = $S / 256.0

    # Red tile with a soft vertical gradient
    $tile = RoundRect (8*$k) (8*$k) (240*$k) (240*$k) (52*$k)
    $rb = New-Object Drawing.Drawing2D.LinearGradientBrush ([Drawing.PointF]::new(0, 0)), ([Drawing.PointF]::new(0, $S)),
        ([Drawing.Color]::FromArgb(232, 46, 38)), ([Drawing.Color]::FromArgb(168, 18, 22))
    $g.FillPath($rb, $tile)

    # Gold folder with a photo peeking out
    $gb = New-Object Drawing.Drawing2D.LinearGradientBrush ([Drawing.PointF]::new(0, 60*$k)), ([Drawing.PointF]::new(0, 200*$k)),
        ([Drawing.Color]::FromArgb(255, 214, 64)), ([Drawing.Color]::FromArgb(242, 168, 0))
    $edge = New-Object Drawing.Pen ([Drawing.Color]::FromArgb(150, 92, 0)), ([Math]::Max(1, 5*$k))
    $back = RoundRect (36*$k) (58*$k) (84*$k) (40*$k) (12*$k)
    $g.FillPath($gb, $back); $g.DrawPath($edge, $back)
    if ($S -ge 32) {
        $photo = RoundRect (62*$k) (72*$k) (120*$k) (86*$k) (8*$k)
        $g.FillPath((New-Object Drawing.SolidBrush ([Drawing.Color]::White)), $photo)
        $sky = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(95, 160, 220))
        $g.FillPolygon($sky, [Drawing.PointF[]]@([Drawing.PointF]::new(72*$k, 130*$k), [Drawing.PointF]::new(104*$k, 92*$k),
            [Drawing.PointF]::new(130*$k, 122*$k), [Drawing.PointF]::new(146*$k, 104*$k), [Drawing.PointF]::new(172*$k, 130*$k)))
    }
    $front = RoundRect (30*$k) (102*$k) (196*$k) (104*$k) (16*$k)
    $shadow = New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(70, 60, 0, 0))
    $g.TranslateTransform(0, 6*$k); $g.FillPath($shadow, $front); $g.TranslateTransform(0, -6*$k)
    $g.FillPath($gb, $front); $g.DrawPath($edge, $front)
    # Green check badge, bottom right
    $cx = 182*$k; $cy = 176*$k; $r = 48*$k
    $g.FillEllipse((New-Object Drawing.SolidBrush ([Drawing.Color]::White)), $cx - $r - 5*$k, $cy - $r - 5*$k, 2*($r + 5*$k), 2*($r + 5*$k))
    $g.FillEllipse((New-Object Drawing.SolidBrush ([Drawing.Color]::FromArgb(47, 158, 68))), $cx - $r, $cy - $r, 2*$r, 2*$r)
    $tick = New-Object Drawing.Pen ([Drawing.Color]::White), ([Math]::Max(2, 14*$k))
    $tick.StartCap = 'Round'; $tick.EndCap = 'Round'; $tick.LineJoin = 'Round'
    $g.DrawLines($tick, [Drawing.PointF[]]@([Drawing.PointF]::new($cx - 22*$k, $cy + 1*$k),
        [Drawing.PointF]::new($cx - 6*$k, $cy + 17*$k), [Drawing.PointF]::new($cx + 24*$k, $cy - 15*$k)))
    $g.Dispose()
    return $bmp
}

# .ico with PNG-encoded images
$sizes = 16, 24, 32, 48, 64, 128, 256
$pngs = foreach ($s in $sizes) { $b = Draw-Icon $s; $ms = New-Object IO.MemoryStream; $b.Save($ms, [Drawing.Imaging.ImageFormat]::Png); $b.Dispose(), $ms.ToArray() | Select -Last 1 }
$fs = [IO.File]::Create($Out); $w = New-Object IO.BinaryWriter $fs
$w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$sizes.Count)
$offset = 6 + 16 * $sizes.Count
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $s = $sizes[$i]; $w.Write([byte]($s % 256)); $w.Write([byte]($s % 256)); $w.Write([byte]0); $w.Write([byte]0)
    $w.Write([uint16]1); $w.Write([uint16]32); $w.Write([uint32]$pngs[$i].Length); $w.Write([uint32]$offset); $offset += $pngs[$i].Length
}
foreach ($p in $pngs) { $w.Write($p) }
$w.Close()
if ($Preview) { $b = Draw-Icon 256; $b.Save($Preview, [Drawing.Imaging.ImageFormat]::Png); $b.Dispose() }
"icon written: $((Get-Item $Out).Length) bytes, sizes $($sizes -join ',')"
