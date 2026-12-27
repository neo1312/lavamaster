# Impresor térmico LAVAMASTER

Pequeño servicio local que imprime los tickets del POS en la impresora térmica.
No usa PDF: el servidor guarda el trabajo en una cola y este programa lo
consulta, arma el ticket en texto plano y lo imprime directo (ESC/POS).

## Cómo funciona

```
POS (navegador) ── POST /pos/print/queue/ ──► servidor (cola de impresión)
servidor ◄── GET /pos/print/pending/ ── poller.py (esta máquina, cada 5 s)
poller.py ── GET /pos/print/ticket/<id>/json/ ──► datos de la orden
poller.py ──► imprime el ticket en la térmica ──► POST /pos/print/ack/<id>/
```

El navegador solo habla con el servidor (misma red o internet); no necesita
alcanzar a la impresora. La máquina con la impresora solo necesita salida a
internet para consultar la cola.

## Instalación (Windows, una sola vez)

1. Instala **Python 3.9+** de https://www.python.org/downloads/ y marca
   *"Add python.exe to PATH"*.
2. Doble clic en **`setup.bat`** (crea el entorno e instala dependencias).
3. Copia **`config.ini.example`** → **`config.ini`** y edítalo:

   ```ini
   [lavamaster]
   server        = https://5.75.162.179   ; servidor LAVAMASTER
   printer       = ferre                  ; nombre de la térmica en esta máquina
   store_name    = LAVAMASTER             ; nombre que sale en el ticket
   sucursal_id   = 1                      ; sale en el ticket: SUC 1 · 000001
   address       =                        ; direccion debajo del nombre (opcional)
   phone         = 5658477700             ; telefono debajo del nombre
   service_line  = Contamos con servicio a domicilio
   promo_message = Promocion Junta 10 tickets y llevate 2 kg gratis o $30 pesos de descuento
   token         =                        ; token de Configuración -> Impresora (opcional)
   ```

   > El asistente de **Configuración** (ERP) genera `config.ini` ya lleno dentro de
   > `impresor-ticket.zip` cuando eliges PC como destino de impresión.

   `phone`, `service_line` y `promo_message` son opcionales (si se dejan vacíos,
   no se imprimen). `service_line` y `promo_message` salen en el footer del
   ticket, cada uno en su propia sección.

   Para ver el **nombre exacto** de la impresora: Panel de control → Impresoras,
   o en PowerShell: `Get-Printer | Select-Object Name`.

   > Nota: la impresora debe aceptar datos ESC/POS crudos (las térmicas nativas
   > lo hacen con su driver). Si solo imprime el driver normal (no térmico),
   > el ticket saldrá en texto plano.
4. Prueba: `poller.py --once` (imprime lo pendiente y termina).
5. Inicia el servicio: `poller.py` (se queda consultando cada 5 segundos). Para
   que arranque con Windows: crea un acceso directo a `poller.py` y ponlo en
   `shell:startup`, o usa el Programador de tareas.

## Linux (CUPS)

Instala `requests` y usa CUPS con la impresora configurada (p. ej. `ferre`):

```bash
python3 -m venv venv
venv/bin/pip install requests
cp config.ini.example config.ini   # edítalo (printer = nombre en CUPS)
venv/bin/python poller.py --once
venv/bin/python poller.py
```

## Solución de problemas

- **Nada se imprime**: revisa `config.ini` (server/printer) y que el servidor
  esté accesible. Si el botón del POS muestra "Enviado a la térmica ✅" pero la
  impresora no saca nada, revisa el nombre de la impresora.
- **Error "no module named requests"**: ejecuta `setup.bat` de nuevo.
- **En Windows sale un error al abrir la impresora**: verifica el nombre exacto
  en `Get-Printer | Select-Object Name` y que el driver acepte datos crudos.
