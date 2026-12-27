package com.lavamaster.pos

import android.content.Context

class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("pos_kiosk", Context.MODE_PRIVATE)

    var baseUrl: String
        get() = sp.getString("base_url", DEFAULT_URL) ?: DEFAULT_URL
        set(v) = sp.edit().putString("base_url", v.trim()).apply()

    var configured: Boolean
        get() = sp.getBoolean("configured", false)
        set(v) = sp.edit().putBoolean("configured", v).apply()

    var autoStart: Boolean
        get() = sp.getBoolean("auto_start", true)
        set(v) = sp.edit().putBoolean("auto_start", v).apply()

    companion object {
        const val DEFAULT_URL = "http://5.75.162.179:8089"
    }
}
