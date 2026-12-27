package com.lavamaster.printerbridge

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.SystemClock

/**
 * Alarma periódica: si el servicio de impresión murió o se quedó colgado
 * (sin consultar la cola), lo reinicia automáticamente.
 */
class WatchdogReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val prefs = Prefs(context)
        val configured = prefs.baseUrl.isNotBlank() && prefs.printerMac.isNotBlank()
        if (configured && prefs.autoStart) {
            val stale = PrintService.running &&
                PrintService.lastLoopAt > 0L &&
                SystemClock.elapsedRealtime() - PrintService.lastLoopAt > 180_000L
            if (!PrintService.running || stale) {
                PrintService.start(context)
            }
            PrintService.scheduleWatchdog(context)
        }
    }
}
