package com.lavamaster.pos

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient

/**
 * Kiosco del POS de Lavamaster: WebView a pantalla completa (inmersivo),
 * horizontal, sin barra de direcciones ni ajustes del navegador.
 */
class MainActivity : Activity() {

    private lateinit var prefs: Prefs
    private lateinit var webView: WebView
    private var lastBase = ""

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = Prefs(this)
        if (!prefs.configured) {
            startActivity(Intent(this, SettingsActivity::class.java))
            finish()
            return
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        webView = WebView(this).apply {
            layoutParams = ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(Color.WHITE)
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.databaseEnabled = true
            settings.useWideViewPort = true
            settings.loadWithOverviewMode = false
            settings.builtInZoomControls = false
            settings.displayZoomControls = false
            settings.setSupportZoom(false)
            settings.cacheMode = WebSettings.LOAD_DEFAULT
            webViewClient = KioskClient()
        }
        setContentView(webView)
        lastBase = prefs.baseUrl
        goToPos()
    }

    private fun posUrl(): String {
        val base = prefs.baseUrl.trim().trimEnd('/')
        return if (base.endsWith("/pos")) base else "$base/pos/"
    }

    private fun goToPos() {
        webView.loadUrl(posUrl())
    }

    private inner class KioskClient : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url.toString()
            if (url.startsWith("lavamaster://settings")) {
                startActivity(Intent(this@MainActivity, SettingsActivity::class.java))
                return true
            }
            if (url.startsWith("lavamaster://retry")) {
                goToPos()
                return true
            }
            return false
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) showOffline(view)
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, errorResponse: WebResourceResponse) {
            if (request.isForMainFrame && errorResponse.statusCode >= 500) showOffline(view)
        }
    }

    private fun showOffline(view: WebView) {
        val html = """
            <html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
            <body style="font-family:sans-serif;text-align:center;padding:3rem 1rem;color:#0f172a">
            <h1>Sin conexion</h1>
            <p>No se pudo cargar <b>${posUrl()}</b></p>
            <p style="margin-top:2rem">
              <a href="lavamaster://retry" style="display:inline-block;padding:1rem 1.5rem;background:#0ea5e9;color:#fff;border-radius:99px;text-decoration:none;font-weight:bold">Reintentar</a>
            </p>
            <p style="margin-top:1.2rem"><a href="lavamaster://settings">Cambiar servidor</a></p>
            </body></html>
        """.trimIndent()
        view.loadDataWithBaseURL(null, html, "text/html", "utf-8", null)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        AlertDialog.Builder(this)
            .setTitle("Lavamaster POS")
            .setItems(arrayOf("Recargar", "Cambiar servidor", "Salir")) { _, which ->
                when (which) {
                    0 -> webView.reload()
                    1 -> startActivity(Intent(this, SettingsActivity::class.java))
                    2 -> finish()
                }
            }
            .setNegativeButton("Cancelar", null)
            .show()
    }

    private fun enterImmersive() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.setDecorFitsSystemWindows(false)
            val controller = window.insetsController
            if (controller != null) {
                controller.hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
                controller.systemBarsBehavior =
                    WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = (
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    or View.SYSTEM_UI_FLAG_FULLSCREEN
                    or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                    or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                )
        }
    }

    override fun onResume() {
        super.onResume()
        if (::webView.isInitialized) {
            enterImmersive()
            if (prefs.baseUrl != lastBase) {
                lastBase = prefs.baseUrl
                goToPos()
            }
        }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) enterImmersive()
    }

    override fun onDestroy() {
        if (::webView.isInitialized) webView.destroy()
        super.onDestroy()
    }
}
