# B5 · daily PC copy

Use the owner's account on a PC set to Taiwan time. The server starts at 19:00 UTC (03:00 Taiwan). The PC checks at 04:30 local time and catches up after sleep or sign-in. Leave the owner signed in, with the screen locked. Windows waits for sign-in if signed out. The owner must first check that no sync or cloud backup includes this folder. Copies contain account and site secrets. Keep them off shared disks.

1. In Windows PowerShell 5.1, stand in the folder with the two files below. Expect **PASS 13 cases**. Stop at any error. Prepare a new key. Press Enter twice for an empty passphrase. Never replace an existing key.

       & {
           $ErrorActionPreference = 'Stop'
           powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\daily-copy.ps1 -SelfTest
           if ($LASTEXITCODE -ne 0) { throw 'Stop and check the preceding command.' }
           $pc = powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\daily-copy.ps1 -Prepare
           if ($LASTEXITCODE -or !$pc) { throw 'Check folder privacy.' }
           Copy-Item .\daily-copy.ps1, .\copy-cases.json -Destination $pc
           Set-Location $pc
           if ((Test-Path .\pc) -or (Test-Path .\pc.pub)) { throw 'A key already exists.' }
           ssh-keygen.exe -t ed25519 -C daily-copy -f .\pc
           if ($LASTEXITCODE -ne 0) { throw 'Stop and check the preceding command.' }
           Get-Content .\pc.pub
       }

2. On the server as root, in the released portal, use only the public line from pc.pub. End the paste with Enter and Ctrl-D. Record the **server** fingerprint shown last.

       umask 077
       cat > /root/tg-copy.pub
       bash deploy/vps/setup-server.sh backups
       bash deploy/vps/setup-server.sh copy-key /root/tg-copy.pub
       systemctl list-timers teachers-games-backup.timer

3. Back on Windows, compare the fingerprint before saying yes. The first line below that uses ssh should return dated file lists only. Confirm a verified copy, then register the schedule. Check that the task points to the permanent local script.

       & {
           $ErrorActionPreference = 'Stop'
           $server = Read-Host 'Server address'
           'list' | ssh.exe -T -F NUL -o HostKeyAlgorithms=ssh-ed25519 -o IdentitiesOnly=yes -i .\pc "tg-copy@$server"
           if ($LASTEXITCODE -ne 0) { throw 'Stop and check the preceding command.' }
           powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\daily-copy.ps1 -Server $server
           if ($LASTEXITCODE -ne 0) { throw 'Stop and check the preceding command.' }
           Get-Content .\copy.log -Tail 1
           powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\daily-copy.ps1 -Server $server -Schedule
           if ($LASTEXITCODE -ne 0) { throw 'Stop and check the preceding command.' }
           Get-ScheduledTaskInfo 'Teachers.games daily copy'
       }

4. Leave the PC signed in. After 04:30 compare the newest verified time in copy.log and the server's /var/log/teachers-games-fetch.log. A visit alone proves no delivery. Check the daily notification after 72 hours without a good backup using a practice PC. Leave the desktop locked for over an hour and unlock it. The warning should still be there. Only OK acknowledges it. A fresh copy should close an outstanding warning within five seconds. Check power and notification settings. G3 needs an unattended success and the separate practice restore in section 6. Keep the last 30 verified copies. Inspect aside- and damaged- folders by hand before removing anything. An incomplete server folder prevents pruning until resolved.

To stop, use `Unregister-ScheduledTask 'Teachers.games daily copy'` and revoke the public line in /var/lib/tg-copy/.ssh/authorized_keys on the server at the sitting. Running copy-key again replaces the one allowed PC key.

## Linux or macOS instead

Put daily_copy.py in the private folder. From deploy/vps run these steps around step 2 above. Use the same host fingerprint check. The Linux desktop needs systemd and notify-send. The Mac uses its own notifications.

    umask 077
    source_dir="$PWD"
    cd "$HOME" && mkdir -m 700 TeachersGamesBackups && cd TeachersGamesBackups || exit 1
    cp "$source_dir/daily_copy.py" .
    ssh-keygen -t ed25519 -C daily-copy -f pc
    cat pc.pub
    # Do step 2, then continue here.
    read -r server
    echo list | ssh -T -F /dev/null -o HostKeyAlgorithms=ssh-ed25519 -o IdentitiesOnly=yes -i pc "tg-copy@$server"
    python3 -B daily_copy.py "$server" && tail -1 copy.log

From this private folder on Linux, with the same shell variable set, run

    mkdir -p ~/.config/systemd/user
    printf '[Unit]\nDescription=Teachers.games copy\n[Service]\nType=oneshot\nExecStart=/usr/bin/python3 -B %%h/TeachersGamesBackups/daily_copy.py %s\n' "$server" > ~/.config/systemd/user/teachers-copy.service
    printf '[Unit]\nDescription=Teachers.games copy\n[Timer]\nOnCalendar=*-*-* 04:30:00\nPersistent=true\n[Install]\nWantedBy=timers.target\n' > ~/.config/systemd/user/teachers-copy.timer
    systemctl --user daemon-reload
    systemctl --user enable --now teachers-copy.timer

On macOS instead, run

    mkdir -p ~/Library/LaunchAgents
    python3 - "$server" <<'PY'
    import pathlib, plistlib, sys
    job = dict(Label='org.teachersgames.copy', RunAtLoad=True,
               ProgramArguments=[sys.executable,'-B',str(pathlib.Path('daily_copy.py').resolve()),sys.argv[1]],
               StartCalendarInterval=dict(Hour=4, Minute=30))
    path = pathlib.Path.home()/'Library/LaunchAgents/org.teachersgames.copy.plist'
    with path.open('xb') as out:
        plistlib.dump(job, out)
    PY
    launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/org.teachersgames.copy.plist
