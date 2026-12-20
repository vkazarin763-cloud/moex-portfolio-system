# Запуск
Из корня выполнить
```bash
for module in market_state book_probe detector catalyst paper paper_coordinator recovery_test report; do python impulse_hunter/$module.py || exit 1; done
```
В Actions выбрать Impulse Hunter - Live observer и нужную ветку. 0 выполняет автономные проверки. Для рынка нужны FINAM_API_SECRET и ненулевое время. При retry_limit смотреть resync_requests и resync_recovered по символам. При сомнении перейти на 3 бумаги и остановить расписание.
