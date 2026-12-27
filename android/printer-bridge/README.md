# Lavamaster Impresora - Puente Bluetooth (tablet)

App Android nativa que consulta la cola de impresión del VPS y envía los bytes
**ESC/POS** (armados en el servidor) a la impresora térmica 58 mm por
**Bluetooth Classic SPP**. Corre en segundo plano (servicio en primer plano),
así que imprime aunque el POS esté cerrado.

Es la misma app que "Ferre Impresora" de Ferre León, adaptada a Lavamaster
(paquete `com.lavamaster.printerbridge`, servidor HTTP en el puerto 8089).

## Cómo funciona

```
POS (Chrome) --POST--> VPS Django  /pos/print/queue/   (crea el trabajo)
                                 ▲
Esta app (servicio) -------------┘  GET /pos/print-jobs/pending/   (bytes ESC/POS base64)
   -> escribe los bytes al socket SPP de la impresora
   -> POST /pos/print-jobs/<job_id>/ack/   (o /fail/)
```

El token (`X-Print-Token`) es el que muestra **Configuración → Impresora
térmica** en el ERP de Lavamaster.

## Requisitos

- Tablet **Android** (API 24+). Chrome no es necesario para imprimir.
- Impresora 58 mm emparejada en **Ajustes → Bluetooth** (PIN `1234`).
- El servidor debe ser alcanzable por la tablet (misma red o internet). En
  prod2 la URL es `http://5.75.162.179:8089` (HTTP, sin certificado).

## Compilar el APK

### Opción A - Android Studio (recomendado)
1. Abre esta carpeta `android/printer-bridge/` en Android Studio.
2. Deja que sincronice Gradle (genera el wrapper si hace falta).
3. `Build → Build Bundle(s) / APK(s) → Build APK(s)`.
4. APK en `app/build/outputs/apk/debug/app-debug.apk`.

### Opción B - línea de comandos
```bash
cd android/printer-bridge
./gradlew assembleDebug
# copiar a static/apk/lavamaster-impresora.apk
```

El APK compilado vive en `static/apk/lavamaster-impresora.apk` y se descarga
desde `/pos/docs/impresora/` (botón "Descargar Lavamaster Impresora").

## Instalar en la tablet

1. Copia el APK a la tablet (USB, Google Drive, etc.) o descárgalo desde la
   página de instrucciones del sistema.
2. Actívala: Ajustes → Seguridad → Fuentes desconocidas / Instalar apps
   desconocidas.
3. Abre el APK e instálala.

## Configurar

1. Abre la app **Lavamaster Impresora**.
2. Pega la **URL base** del sistema (ej. `http://5.75.162.179:8089`).
3. Pega el **Token** que aparece en **Configuración → Impresora térmica**.
4. Elige la **impresora emparejada** de la lista.
5. **Guardar** → **Probar conexión** → **Probar impresión**.
6. **Iniciar** (y deja activado "Iniciar al encender la tablet").

## Reconexión automática (v1.1)

- El servicio es primer plano + `START_STICKY`; si Android lo mata o cierran la
  app desde "recientes", se reagenda solo (alarma) y el **watchdog** lo revive
  cada 10 minutos si no está corriendo o si lleva >3 min sin consultar la cola.
- Al conectar Bluetooth reintenta con socket seguro y luego inseguro; si falla
  la escritura, reconecta y reimprime una vez antes de reportar fallo (el
  trabajo se reintenta solo en la cola).
- En la app hay un botón **"Quitar ahorro de batería"** — acéptalo para que el
  fabricante no mate el servicio en segundo plano.
- Para que el arranque al encender funcione en Android 10+ dale permiso de
  **Mostrar sobre otras apps** (Ajustes → Apps → Lavamaster Impresora).

## Notas

- Android 12+: concede permisos de **Dispositivos cercanos** (Bluetooth) y
  notificaciones.
- En algunos fabricantes (Xiaomi, Huawei) habilita el **autoarranque** y
  desactiva la **optimización de batería** para que el servicio no se detenga.
- La app no arma el ticket: el servidor manda los bytes ESC/POS listos, iguales
  a los del poller de PC (`ticket_printer/poller.py`).
