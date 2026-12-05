"""Notification: спливаюче повідомлення Windows, коли Claude чекає на відповідь."""
import subprocess
from _common import read_input

msg = (read_input().get("message") or "Claude чекає на вашу відповідь").replace("'", "’")[:200]
ps = ("Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing;"
      "$n=New-Object System.Windows.Forms.NotifyIcon; $n.Icon=[System.Drawing.SystemIcons]::Information;"
      f"$n.Visible=$true; $n.ShowBalloonTip(6000,'BANNER LAB · Claude','{msg}','Info'); Start-Sleep 7; $n.Dispose()")
subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                 creationflags=0x08000000)  # CREATE_NO_WINDOW
