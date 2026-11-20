# Проверка файлов JARVIS

Архив проверен по содержимому. Если при локальном извлечении имена снова не соответствуют тексту, не начинай разработку и не переименовывай документы по догадке.

1. Распакуй весь ZIP целиком в **новую пустую папку**. Внутри должна оказаться папка `JARVIS` с `AGENTS.md`, `.gitignore`, `README.md`, `START_HERE.md`, `docs/`.
2. Открой PowerShell в папке `JARVIS` и выполни проверку контрольных сумм:

```powershell
Get-Content .\SHA256SUMS.txt | ForEach-Object {
    if ($_ -match '^([0-9a-f]{64})  (.+)$') {
        $expected = $Matches[1]
        $relative = $Matches[2]
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $relative).Hash.ToLowerInvariant()
        if ($actual -ne $expected) { Write-Host "MISMATCH: $relative" -ForegroundColor Red }
        else { Write-Host "OK: $relative" -ForegroundColor Green }
    }
}
```

3. Убедись, что отсутствуют строки `MISMATCH` и ошибки `Get-FileHash`. Затем открой `AGENTS.md`: его первая строка должна быть `# JARVIS — instructions for Codex`.
4. Если уже есть старый репозиторий с изменениями, **не удаляй .git и не затирай исходные файлы автоматически**. Сначала сравни папки и перенеси только проверенную документацию; при наличии твоих изменений согласуй перенос отдельно.

`SHA256SUMS.txt` перечисляет содержимое исходного комплекта и не является исполняемым файлом.
