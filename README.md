# COSTERA: обновление (этап 1)

Что заменить в репозитории GitHub:
1. Загрузить (Add file → Upload files, с заменой): `app.py`, `db.py`, `ui.py`, `shifts.py`, `desk.py`, `requirements.txt`, `iiko_invoice.py`, `iiko_cloud.py`.
2. Удалить старые файлы: `manager_modules.py`, `finance_documents.py`, `app (1).py`.
3. Render пересоберёт сервис сам. После деплоя откройте «Диагностика» и пришлите скриншот.

Постоянная база: создайте Postgres в Render и добавьте его адрес в переменную `DATABASE_URL`
(без неё данные смен хранятся во временном файле и пропадают при перезапуске).
