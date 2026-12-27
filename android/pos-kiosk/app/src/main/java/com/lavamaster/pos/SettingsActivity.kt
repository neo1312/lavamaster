package com.lavamaster.pos

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.ViewGroup
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast

class SettingsActivity : Activity() {

    private lateinit var prefs: Prefs
    private lateinit var urlInput: EditText
    private lateinit var autoStartCheck: CheckBox

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)

        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(20), dp(24), dp(20))
        }
        val scroll = ScrollView(this).apply { addView(col) }

        col.addView(label("Servidor Lavamaster (URL base)"))
        urlInput = EditText(this).apply {
            setText(prefs.baseUrl)
            hint = "http://5.75.162.179:8089"
            inputType = InputType.TYPE_TEXT_VARIATION_URI
        }
        col.addView(urlInput)
        col.addView(label("La app abrirá <URL>/pos/ a pantalla completa en horizontal."))

        autoStartCheck = CheckBox(this).apply {
            text = "Iniciar al encender la tablet"
            isChecked = prefs.autoStart
        }
        col.addView(autoStartCheck)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.canDrawOverlays(this)) {
            col.addView(label("Para el inicio automático en Android 10+ dale permiso de \"Mostrar sobre otras apps\"."))
            val permBtn = Button(this).apply {
                text = "Dar permiso de inicio automático"
                setOnClickListener {
                    startActivity(
                        Intent(
                            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                            Uri.parse("package:$packageName")
                        )
                    )
                }
            }
            col.addView(permBtn)
        }

        val saveBtn = Button(this).apply {
            text = "Guardar y abrir POS"
            setOnClickListener {
                val url = urlInput.text.toString().trim()
                if (url.isBlank()) {
                    Toast.makeText(this@SettingsActivity, "Escribe la URL del servidor", Toast.LENGTH_LONG).show()
                    return@setOnClickListener
                }
                prefs.baseUrl = url
                prefs.autoStart = autoStartCheck.isChecked
                prefs.configured = true
                startActivity(Intent(this@SettingsActivity, MainActivity::class.java))
                finish()
            }
        }
        col.addView(saveBtn)

        setContentView(scroll)
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun label(text: String): TextView = TextView(this).apply {
        this.text = text
        textSize = 15f
        setPadding(0, dp(12), 0, dp(4))
    }
}
