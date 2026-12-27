package com.lavamaster.printerbridge

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Minimal API client for the Django print queue.
 *
 * Lavamaster is HTTP-only on the VPS (e.g. http://5.75.162.179:8089), so plain
 * HttpURLConnection is enough. The tablet must reach the server (internet).
 */
class Api(context: Context, baseUrl: String, private val token: String) {

    private val appContext = context.applicationContext
    private val baseUrl = normalize(baseUrl)

    private fun normalize(raw: String): String {
        var u = raw.trim().trimEnd('/')
        if (u.isNotEmpty() && !u.startsWith("http://") && !u.startsWith("https://")) {
            u = "http://$u"
        }
        return u
    }

    private fun open(path: String, method: String): HttpURLConnection {
        val conn = URL(baseUrl + path).openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 15000
        conn.readTimeout = 20000
        conn.setRequestProperty("X-Print-Token", token)
        conn.setRequestProperty("Accept", "application/json")
        return conn
    }

    fun pendingJobs(): JSONArray {
        val conn = open("/pos/print-jobs/pending/", "GET")
        return try {
            conn.inputStream.bufferedReader().use { JSONArray(it.readText()) }
        } finally {
            conn.disconnect()
        }
    }

    /** Connectivity/auth check. Returns the store name on success, throws otherwise. */
    fun ping(): String {
        val conn = open("/pos/print-jobs/ping/", "GET")
        return try {
            val code = conn.responseCode
            if (code in 200..299) {
                conn.inputStream?.bufferedReader()?.use { it.readText() } ?: ""
            } else {
                val err = conn.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
                throw IllegalStateException("HTTP $code $err")
            }
        } finally {
            conn.disconnect()
        }
    }

    fun ack(jobId: String) = post("/pos/print-jobs/$jobId/ack/", "{}")

    fun fail(jobId: String, error: String, retry: Boolean) {
        val body = JSONObject().put("error", error.take(500)).put("retry", retry).toString()
        post("/pos/print-jobs/$jobId/fail/", body)
    }

    private fun post(path: String, body: String) {
        val conn = open(path, "POST")
        try {
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            conn.inputStream.use { it.readBytes() }
        } finally {
            conn.disconnect()
        }
    }
}
