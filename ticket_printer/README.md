# Impresor térmico LAVAMASTER (Windows)

Pequeño servicio local que recibe la señal del botón **🖨️ Imprimir ticket** del
POS, busca la orden por su número de ticket y la imprime en la impresora térmica.
Imprime **el mismo PDF** (mismo template térmico) que muestra el navegador, así
la salida es idéntica.

## Cómo funciona

```
Botón "Imprimir ticket" en el POS (navegador)
      │  fetch directo (misma red local)
      ▼
listener.py (esta máquina Windows, puerto 8765)
      │  busca orden por número (API JWT)
      │  descarga /api/orders/<id>/ticket_pdf/
      ▼
Impresora térmica (Windows driver, GDI)
```

El navegador manda la señal directo al listener porque la impresora está en la
misma red local; el servidor (VPS) no la puede alcanzar.

## Instalación (una sola vez)

1. Instala **Python 3.9+** de https://www.python.org/downloads/ y marca
   *"Add python.exe to PATH"*.
2. Doble clic en **`setup.bat`** (crea el entorno e instala dependencias).
3. Copia **`config.ini.example`** → **`config.ini`** y edítalo:

   ```ini
   server   = http://5.75.162.179:8086   ; producción
   username = admin                      ; tu usuario del POS
   password =                            ; vacío = lo pide la 1ª vez
   printer  =                            ; nombre de la térmica en Windows
   port     = 8765
   dpi      = 0                          ; 203 o 300
   secret   =                            ; mismo que THERMAL_PRINTER_SECRET
   ```

   Para ver el **nombre exacto** de la impresora: Panel de control → Impresoras,
   o en PowerShell: `Get-Printer | Select-Object Name`.

4. Prueba manual: `listener.py --once 000004` o `listener.py --scan`
   (escaneas/escribes el número + Enter e imprime).

5. Inicia el servicio: `listener.py` (se queda escuchando). Para que arranque
   con Windows: crea un acceso directo a `listener.py` y ponlo en
   `shell:startup`, o usa el Programador de tareas.

## Configurar el servidor (una sola vez)

En el servidor (stage y/o prod), añade a `.env` la IP de esta máquina:

```env
THERMAL_PRINTER_URL=http://192.168.1.50:8765
THERMAL_PRINTER_SECRET=misecreto
```

- `THERMAL_PRINTER_URL` vacío = el botón solo abre el PDF (sin térmica).
- `THERMAL_PRINTER_SECRET` debe coincidir con `secret` del `config.ini`.
  Si pones uno, pon el mismo en ambos lados; si está vacío en ambos, no se
  verifica (solo en red de confianza).

## Uso del listener

| Comando | Qué hace |
|---|---|
| `listener.py` | Servidor HTTP local (puerto `port`). El POS lo dispara. |
| `listener.py --once 000004` | Imprime un ticket y termina. |
| `listener.py --scan` | Bucle manual (escáner o teclado). |

Endpoints:
- `GET /print?number=000004&secret=…` → imprime y responde JSON.
- `GET /health` → comprueba que el servicio responde.

## Solución de problemas

- **El botón abre el PDF en vez de imprimir**: el navegador no alcanza al
  listener. Comprueba: listener corriendo, `http://IP-DE-ESTA-MÁQUINA:8765/health`
  desde el navegador del POS, y que `THERMAL_PRINTER_URL` use la IP correcta.
- **`pywin32` / PyMuPDF no instalados**: ejecuta `setup.bat` de nuevo.
- **La térmica imprime muy pequeño / se corta**: revisa que el tamaño de papel
  del driver sea 80mm (o 58mm) y ajusta `dpi`.
