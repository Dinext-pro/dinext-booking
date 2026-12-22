[English version](README.md)

# Dinext Booking

Dinext Booking даёт команде общий каталог и карту для бронирования рабочих мест, помещений, парковки и переносного оборудования. Администратор задаёт свои типы ресурсов, права и правила.

## Установка

Требуются Dinext Platform и ERPNext v15 с Dinext Common. В существующем bench установите приложение и соберите его ресурсы.

```sh
bench get-app https://github.com/Dinext-pro/dinext-booking.git
bench --site localhost install-app dinext_booking
bench build --app dinext_booking
bench --site localhost clear-cache
```

Откройте «Настройки бронирования» в Desk. Назначьте роли и права на нужные территории ERPNext. Создайте типы и карточки ресурсов, затем опубликуйте схему через рабочую область приложения. Пользовательский портал находится по адресу `/booking`.

Дополнительные интеграции зависят от установленных и включённых приложений. См. [настройку и эксплуатацию](docs/configuration.ru.md).

Лицензия GPL-3.0.
