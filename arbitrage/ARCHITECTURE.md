# ARCHITECTURE

Finam REST → каталог и спецификации. WebSocket → finam_wire → market_data → live_basis. Возраст считается по самому старому компоненту лучших цен. REST-сверка не обновляет время биржи. intraday_research моделирует независимые позиции. execution_sim и execution_guard изолированы от брокера.
