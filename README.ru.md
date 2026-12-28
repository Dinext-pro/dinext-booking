[English](README.md)

<!-- dinext-presentation:start -->
<p align="center">
  <a href="https://dinext.ru"><img src="https://raw.githubusercontent.com/Dinext-pro/dinext-common/main/docs/assets/readme/dinext-logo.png" alt="Dinext" width="128"></a>
</p>
<h1 align="center">Dinext Booking</h1>

<hr>

<p align="center">Бронируйте рабочие места, переговорные, парковки и переносное оборудование в общем каталоге и на карте.</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/Dinext-pro/dinext-common/main/docs/assets/readme/overview.png" alt="Рабочее пространство платформы Dinext" width="960">
</p>
<p align="center"><sub>Рабочее пространство платформы Dinext.</sub></p>

<p align="center">
  <a href="https://dinext.ru">Сайт</a> · <a href="https://docs.dinext.ru">Документация</a>
</p>
<!-- dinext-presentation:end -->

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

В Desk откройте **Настройки бронирования → Общие настройки → Настроить локацию**. Выберите компанию и локацию ERPNext, затем введите код первого ресурса. Базовый профиль Dinext и четыре типа ресурсов уже готовы. До публикации плана можно бронировать из списка в разделе **Мои бронирования** или по адресу `/booking`.

Дополнительные интеграции зависят от установленных и включённых приложений. См. [настройку и эксплуатацию](docs/configuration.ru.md).

Лицензия GPL-3.0.

## Письма о бронировании

Канал Email формирует стандартное сообщение и отрисовывает шаблон, выбранный в правиле бронирования, на языке получателя. Dinext Common ищет перевод каждой фразы на языке получателя, языке сайта и английском. В своём шаблоне используйте `_()` для переводимой фразы и `{{ message }}` для локализованного сообщения о бронировании. Шаблон также получает `booking_url` и `recipient`.
