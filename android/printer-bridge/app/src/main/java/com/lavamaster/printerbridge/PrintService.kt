package com.lavamaster.printerbridge

import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import kotlin.concurrent.thread

/**
 * Foreground service that polls the remote print queue and prints jobs over SPP.
 * Runs even when the POS page/app is closed.
 */
class PrintService : Service() {

    companion object {
        private const val TAG = "PrintService"
        private const val CHANNEL_ID = "print_bridge"
        private const val NOTIF_ID = 1001

        @Volatile
        var running = false
            private set

        @Volatile
        var lastStatus: String = "Iniciando..."

        @Volatile
        var lastLoopAt: Long = 0L
            private set

        @Volatile
        private var stoppedByUser = false

        fun start(context: Context) {
            stoppedByUser = false
            val i = Intent(context, PrintService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) context.startForegroundService(i)
            else context.startService(i)
        }

        fun stop(context: Context) {
            stoppedByUser = true
            context.stopService(Intent(context, PrintService::class.java))
        }

        fun restart(context: Context) {
            stoppedByUser = false
            context.stopService(Intent(context, PrintService::class.java))
            start(context)
        }

        private fun watchdogPendingIntent(context: Context): PendingIntent {
            val i = Intent(context, WatchdogReceiver::class.java)
            return PendingIntent.getBroadcast(
                context, 2001, i,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
        }

        /** Alarma periódica (10 min) que revive el servicio si el sistema lo mató. */
        fun scheduleWatchdog(context: Context) {
            val am = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            am.setInexactRepeating(
                AlarmManager.ELAPSED_REALTIME_WAKEUP,
                SystemClock.elapsedRealtime() + 60_000L,
                10 * 60_000L,
                watchdogPendingIntent(context)
            )
        }

        /** Reintento único tras quitar la app de recientes o si el servicio muere. */
        fun scheduleRestart(context: Context, delayMs: Long = 1500L) {
            val am = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            am.set(
                AlarmManager.ELAPSED_REALTIME_WAKEUP,
                SystemClock.elapsedRealtime() + delayMs,
                watchdogPendingIntent(context)
            )
        }
    }

    private lateinit var prefs: Prefs

    @Volatile
    private var alive = true

    override fun onCreate() {
        super.onCreate()
        prefs = Prefs(this)
        createChannel()
        startForeground(NOTIF_ID, buildNotification("Iniciando..."))
        scheduleWatchdog(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!running) {
            alive = true
            running = true
            thread(name = "print-loop") { loop() }
        }
        scheduleWatchdog(this)
        return START_STICKY
    }

    private fun configured(): Boolean =
        prefs.baseUrl.isNotBlank() && prefs.printerMac.isNotBlank()

    private fun loop() {
        while (alive) {
            lastLoopAt = SystemClock.elapsedRealtime()
            val baseUrl = prefs.baseUrl
            val mac = prefs.printerMac
            if (baseUrl.isBlank() || mac.isBlank()) {
                lastStatus = "Configura URL e impresora"
                updateNotification()
                sleep(5000)
                continue
            }

            try {
                val api = Api(this, baseUrl, prefs.token)
                val jobs = api.pendingJobs()
                if (jobs.length() > 0) {
                    val printer = SppPrinter(mac)
                    try {
                        printer.connect()
                        for (i in 0 until jobs.length()) {
                            val job = jobs.getJSONObject(i)
                            val id = job.getString("job_id")
                            val bytes = Base64.decode(job.getString("data_b64"), Base64.DEFAULT)
                            try {
                                printer.write(bytes)
                                api.ack(id)
                                lastStatus = "Impreso job #$id"
                                Log.i(TAG, "Printed job $id")
                            } catch (e: Exception) {
                                // Reintenta una vez reconectando el Bluetooth
                                try {
                                    printer.close()
                                    printer.connect()
                                    printer.write(bytes)
                                    api.ack(id)
                                    lastStatus = "Impreso job #$id (reconectado)"
                                    Log.i(TAG, "Printed job $id after reconnect")
                                } catch (e2: Exception) {
                                    api.fail(id, e2.message ?: "print error", true)
                                    lastStatus = "Fallo job #$id: ${e2.message ?: "error"}"
                                    Log.e(TAG, "Failed job $id", e2)
                                }
                            }
                        }
                    } finally {
                        printer.close()
                    }
                } else {
                    lastStatus = "Esperando trabajos..."
                }
            } catch (e: Exception) {
                lastStatus = "Sin conexion: ${e.message}"
                Log.w(TAG, "Poll error: ${e.message}")
            }

            updateNotification()
            sleep((prefs.intervalSec.coerceIn(1, 60) * 1000).toLong())
        }
    }

    private fun sleep(ms: Long) {
        try {
            Thread.sleep(ms)
        } catch (_: InterruptedException) {
        }
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(CHANNEL_ID, "Puente de impresion", NotificationManager.IMPORTANCE_LOW)
            ch.setShowBadge(false)
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).createNotificationChannel(ch)
        }
    }

    private fun buildNotification(text: String): Notification {
        val pi = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )

        return newBuilder()
            .setContentTitle("Lavamaster - Impresora")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
            .setContentIntent(pi)
            .setOngoing(true)
            .build()
    }

    @Suppress("DEPRECATION")
    private fun newBuilder(): Notification.Builder {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
            Notification.Builder(this, CHANNEL_ID)
        else
            Notification.Builder(this)
    }

    private fun updateNotification() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(NOTIF_ID, buildNotification(lastStatus))
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // Si cierran la app desde "recientes", el servicio sigue vivo y se re-agenda solo.
        if (::prefs.isInitialized && !stoppedByUser && prefs.autoStart && configured()) {
            scheduleRestart(this, 1500L)
        }
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        alive = false
        running = false
        if (::prefs.isInitialized && !stoppedByUser && prefs.autoStart && configured()) {
            scheduleRestart(this, 3000L)
        }
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
