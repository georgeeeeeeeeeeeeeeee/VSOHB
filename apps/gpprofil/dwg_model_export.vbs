Option Explicit
Dim application, document, selection, point, inputPath, outputPath, description
Dim modelCount, paperCount, layerCount, selectedCount

If WScript.Arguments.Count <> 2 Then WScript.Quit 2
inputPath = WScript.Arguments(0)
outputPath = WScript.Arguments(1)

On Error Resume Next
Set application = GetObject(, "Icad.Application")
If Err.Number = 0 Then
    WScript.Echo "Eine CAD-Sitzung ist bereits aktiv. Bitte zuerst schliessen."
    WScript.Quit 2
End If
Err.Clear
Set application = CreateObject("Icad.Application")
If Err.Number <> 0 Then
    WScript.Echo "CAD konnte nicht gestartet werden: " & Err.Description
    WScript.Quit 1
End If
Err.Clear
Set document = application.Documents.Open(inputPath, True)
If Err.Number <> 0 Then
    description = Err.Description
    application.Quit
    WScript.Echo "DWG konnte nicht geoeffnet werden: " & description
    WScript.Quit 1
End If
Err.Clear
Set selection = document.SelectionSets.Add("GPProfilExport")
Set point = application.Library.CreatePoint(0, 0, 0)
selection.Select 11, point, point
If Err.Number <> 0 Then
    description = Err.Description
    document.Close False
    application.Quit
    WScript.Echo "Zeichnungsauswahl fehlgeschlagen: " & description
    WScript.Quit 1
End If
selectedCount = selection.Count
modelCount = document.ModelSpace.Count
paperCount = document.PaperSpace.Count
layerCount = document.Layers.Count
Err.Clear
document.Export outputPath, "DXF", selection
If Err.Number <> 0 Then
    description = Err.Description
    document.Close False
    application.Quit
    WScript.Echo "DXF-Export fehlgeschlagen: " & description
    WScript.Quit 1
End If
document.Close False
Err.Clear
Set document = application.Documents.Open(outputPath, True)
If Err.Number <> 0 Then
    description = Err.Description
    application.Quit
    WScript.Echo "Exportierte DXF konnte nicht geoeffnet werden: " & description
    WScript.Quit 1
End If
WScript.Echo "Original: Modell=" & modelCount & " Papier=" & paperCount & " Layer=" & layerCount & " Auswahl=" & selectedCount
WScript.Echo "DXF: Modell=" & document.ModelSpace.Count & " Papier=" & document.PaperSpace.Count & " Layer=" & document.Layers.Count
document.Close False
application.Quit
WScript.Quit 0