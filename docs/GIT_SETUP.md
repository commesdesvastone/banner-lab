# Підключити E:\BannerLab до GitHub (один раз)

Потрібні: Git for Windows (https://git-scm.com/download/win) і репозиторій на GitHub
(той самий, що в release.yml / у налаштуваннях оновлень програми).

## Якщо репозиторій на GitHub уже має код
```bat
cd /d E:\BannerLab
git init -b main
git remote add origin https://github.com/<ЛОГІН>/<РЕПОЗИТОРІЙ>.git
git fetch origin
git reset --mixed origin/main
git status
```
`reset --mixed` не чіпає файли на диску: після нього `git status` покаже, чим локальна папка відрізняється від GitHub.
Далі:
```bat
git add -A
git commit -m "Якість: журнал помилок, кеш прев'ю, еталони експорту, ruff/mypy, CI на Windows"
git push -u origin main
```

## Якщо репозиторій порожній (або новий)
```bat
cd /d E:\BannerLab
git init -b main
git add -A
git commit -m "BannerLab: перший коміт"
git remote add origin https://github.com/<ЛОГІН>/<РЕПОЗИТОРІЙ>.git
git push -u origin main
```

## Перевірка
- `git status` не повинен показувати `bin/`, `.venv/`, `logs/` (їх ховає `.gitignore`; ffmpeg.exe більший за ліміт GitHub).
- На GitHub → вкладка **Actions** → «Tests»: після кожного `git push` запускаються ruff + mypy і всі тести на Windows (~10 хв).
- Реліз як і раніше: `git tag v1.6.0 && git push origin v1.6.0`.
