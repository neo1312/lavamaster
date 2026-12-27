# Lavamaster POS - Kiosco (tablet Android)

App Android mínima que abre el POS de Lavamaster en un WebView a **pantalla
completa, en horizontal**, sin barra de direcciones ni ajustes del navegador.
Pensada para tablets de 10" en el mostrador.

## Cómo funciona

- Abre `<servidor>/pos/` en un WebView (la misma app web del servidor).
- Pantalla inmersiva (oculta barra de estado y navegación), pantalla siempre
  encendida, bloqueada en horizontal.
- Espera las cookies de sesión/login igual que Chrome.
- Primera vez: pide la **URL base** (por defecto `http://5.75.162.179:8089`).
- Dentro de la app, presiona **Atrás** para: Recargar, Cambiar servidor o Salir.
- Si no hay conexión muestra una página de error con botón Reintentar.
- "Iniciar al encender la tablet" usa `BOOT_COMPLETED`; en Android 10+ concede
  el permiso de **Mostrar sobre otras apps** desde la pantalla de configuración
  de la app (botón incluido).

La app de impresión Bluetooth sigue siendo **Lavamaster Impresora**
(`android/printer-bridge`): esta app solo muestra el POS.

## Compilar el APK

```bash
cd android/pos-kiosk
./gradlew assembleDebug
# copiar a static/apk/lavamaster-pos.apk
```

Requiere JDK 17 + Android SDK (compileSdk 34). Sin dependencias externas.
El APK publicado se descarga desde `/pos/device/` o desde Configuración.
