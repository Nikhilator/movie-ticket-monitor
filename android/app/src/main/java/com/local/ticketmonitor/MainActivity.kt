package com.local.ticketmonitor

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity

/**
 * Single-activity router used by ntfy's "Open in app" action.
 *
 * The provider applications own their private deep-link formats. We therefore try
 * the exact URL first, then the provider/movie fallback, and finally the browser.
 * No login, seat selection, or payment is performed here.
 */
class MainActivity : ComponentActivity() {
    private lateinit var status: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        createView()
        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIntent(intent)
    }

    private fun createView() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 72, 48, 48)
        }
        val title = TextView(this).apply {
            text = getString(com.local.ticketmonitor.R.string.app_name)
            textSize = 26f
        }
        status = TextView(this).apply {
            text = getString(com.local.ticketmonitor.R.string.route_waiting)
            textSize = 16f
            setPadding(0, 24, 0, 0)
        }
        root.addView(title)
        root.addView(status)
        setContentView(root)
    }

    private fun handleIntent(intent: Intent?) {
        val data = intent?.data ?: run {
            status.text = getString(com.local.ticketmonitor.R.string.route_waiting)
            return
        }
        val platform = data.getQueryParameter("platform").orEmpty().lowercase()
        val direct = data.getQueryParameter("deep_link").orEmpty()
        val fallback = data.getQueryParameter("fallback").orEmpty()
        val label = data.getQueryParameter("label").orEmpty()
        val providerName = when (platform) {
            "bookmyshow", "bms" -> "BookMyShow"
            "district" -> "District"
            else -> "provider"
        }
        if (direct.isNotBlank() && isAllowedLink(direct) && launchUri(Uri.parse(direct))) {
            status.text = "Opening $providerName${if (label.isNotBlank()) " · $label" else ""}"
            finish()
            return
        }
        if (fallback.isNotBlank() && isAllowedLink(fallback) && launchUri(Uri.parse(fallback))) {
            status.text = getString(com.local.ticketmonitor.R.string.route_fallback)
            finish()
            return
        }
        status.text = getString(com.local.ticketmonitor.R.string.route_error)
    }

    private fun isAllowedLink(value: String): Boolean {
        val scheme = Uri.parse(value).scheme?.lowercase()
        return scheme == "http" || scheme == "https" || scheme == "intent" || scheme == "bms" || scheme == "bookmyshow" || scheme == "district"
    }

    private fun launchUri(uri: Uri): Boolean {
        val intent = Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE)
        return try {
            val resolved = intent.resolveActivity(packageManager) ?: return false
            if (isBrowserPackage(resolved.packageName) && uri.scheme?.lowercase() in setOf("http", "https")) return false
            startActivity(intent)
            true
        } catch (_: ActivityNotFoundException) {
            false
        } catch (_: SecurityException) {
            false
        }
    }

    private fun isBrowserPackage(packageName: String): Boolean = packageName in setOf(
        "com.android.chrome",
        "com.android.browser",
        "org.mozilla.firefox",
        "com.microsoft.emmx",
        "com.brave.browser",
        "com.sec.android.app.sbrowser",
    )
}
