Option Explicit
Dim application, document, index, temporaryPath
If WScript.Arguments.Count <> 1 Then WScript.Quit 2
temporaryPath = WScript.Arguments(0)
On Error Resume Next
Set application = GetObject(, "Icad.Application")
If Err.Number <> 0 Then WScript.Quit 0
Err.Clear
For index = application.Documents.Count - 1 To 0 Step -1
    Set document = application.Documents.Item(index)
    If LCase(document.FullName) = LCase(temporaryPath) Then
        document.Close False
        If Err.Number <> 0 Then
            WScript.Echo "Testzeichnung konnte nicht geschlossen werden: " & Err.Description
            WScript.Quit 1
        End If
    End If
Next
If application.Documents.Count = 0 Then application.Quit
WScript.Quit 0