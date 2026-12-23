# Android-оболонка «Квартира 34»

Вихідники Android-оболонки (WebView + FCM push + камера/файли) для програми «Квартира 34». Сама програма — це `index.html` у корені репозиторію, оболонка завантажує її з GitHub Pages і має копію всередині APK як запасну.

## Що тут є

- `src/` — Java-код: `MainActivity.java`, `KvartiraMessagingService.java`
- `AndroidManifest.xml`
- `res/` — іконки, стилі, `xml/file_paths.xml`
- `build_vXX.py` — скрипти збірки APK без Gradle (aapt2 + javac + d8 + apksigner). Найновіший — з найбільшим номером.

## Що потрібно для збірки

- JDK 17
- Android SDK: build-tools 35.0.0 і platform android-35
- Python 3 і curl (залежності Firebase/AndroidX скрипт скачує сам із Google Maven і Maven Central)
- `google-services.json` від Firebase-проєкту `kvartira-34` — покласти поруч зі скриптом збірки. У репозиторій він не входить.
- Debug-ключ підпису: скрипт шукає `../kvartira34-apk-build/manual/debug.keystore` відносно папки зі скриптом. Якщо ключа немає, створіть свій:
  `keytool -genkeypair -keystore debug.keystore -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 -storepass android -keypass android`
  і поправте шлях у скрипті. Увага: APK з іншим ключем не встановиться поверх старого — доведеться видаляти програму.

У скриптах шляхи до SDK і JDK прописані під конкретну машину (`/home/hatch/workspace/proactivity/...`) — змініть `SDK` і `JAVA_HOME` на початку скрипта під свої.

## Як зібрати нову версію

1. Скопіюйте найновіший `build_vXX.py` у новий із наступним номером.
2. У новому скрипті підніміть `VERSION_CODE`, `VERSION_NAME`, назву вихідного APK і папку `WORK` (build-vXX).
3. Скрипт сам бере `index.html` із кореня репозиторію (шлях `../../kvartira34-github/index.html` відносно папки оболонки — поправте під своє розташування) і підставляє потрібний `APP_VERSION_CODE` у копію всередині APK.
4. Запустіть: `python3 build_vXX.py`
5. Готовий APK зʼявиться поруч зі скриптом. Опублікуйте його у GitHub Releases і оновіть `version.json` у корені репозиторію.

## Важливо

- Не комітьте `google-services.json`, ключі підпису (`*.keystore`) і готові APK у git — APK ідуть у Releases.
- Перед оновленням APK на GitHub спочатку додайте повідомлення у вікно «Що нового» в `index.html`.
