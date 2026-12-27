package com.lavamaster.pos

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Abre el POS automáticamente al encender la tablet. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action == Intent.ACTION_BOOT_COMPLETED) {
            val prefs = Prefs(context)
            if (prefs.autoStart && prefs.configured) {
                val i = Intent(context, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(i)
            }
        }
    }
}
