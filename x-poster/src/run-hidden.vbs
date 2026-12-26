' Runs: node.exe watch.js --background, with no window, and waits for it, so that
' Task Scheduler knows the watcher is still running.
q = Chr(34)
CreateObject("WScript.Shell").Run q & WScript.Arguments(0) & q & " " & q & WScript.Arguments(1) & q & " --background", 0, True
