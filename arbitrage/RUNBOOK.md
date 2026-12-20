# RUNBOOK

Из корня на Python 3.12 выполнить python -m unittest discover -s arbitrage/tests -v. Для WS нужен websockets>=14,<17 и FINAM_SECRET из FINAM_API_SECRET. После обрыва требовать новый снимок. Не восстанавливать исполнение по последней цене.
