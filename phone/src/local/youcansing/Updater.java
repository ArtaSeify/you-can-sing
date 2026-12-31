package local.youcansing;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInstaller;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.math.BigInteger;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.DigestInputStream;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.Signature;
import java.security.spec.RSAPublicKeySpec;
import org.json.JSONObject;

/** Finds new versions at the address in release.json, like youcansing/updates.py on the PC, and hands them to Android. */
final class Updater {
    interface Failed { void because(String why); }

    // Different every time, so no other app on the phone can pretend to be Android answering.
    private static final String DONE = "local.singingapp.INSTALLED." + java.util.UUID.randomUUID();
    private static final long MOST_BYTES = 200L * 1024 * 1024;

    private final Activity app;
    private final Failed failed;

    private final BroadcastReceiver answers = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent ask = intent.getParcelableExtra(Intent.EXTRA_INTENT);
                app.startActivity(ask);
            } else if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
                failed.because("Android couldn't install the update. You still have the version you had.");
            }
        }
    };

    Updater(Activity app, Failed failed) {
        this.app = app;
        this.failed = failed;
        IntentFilter filter = new IntentFilter(DONE);
        if (Build.VERSION.SDK_INT >= 33) app.registerReceiver(answers, filter, Context.RECEIVER_NOT_EXPORTED);
        else app.registerReceiver(answers, filter);
    }

    void close() { app.unregisterReceiver(answers); }

    String release() throws IOException {
        try (InputStream in = app.getAssets().open("release.json")) { return text(in, 1 << 20); }
    }

    private static String text(InputStream in, int most) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] part = new byte[1 << 14];
        for (int n; (n = in.read(part)) > 0; ) {
            out.write(part, 0, n);
            if (out.size() > most) throw new IOException("too big");
        }
        return new String(out.toByteArray(), StandardCharsets.UTF_8);
    }

    private static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        connection.setConnectTimeout(10_000);
        connection.setReadTimeout(20_000);
        connection.setUseCaches(false);
        connection.setRequestProperty("User-Agent", "YouCanSing");
        if (connection.getResponseCode() != 200) {
            connection.disconnect();
            throw new IOException("answered " + connection.getResponseCode());
        }
        return connection;
    }

    /** What the newest version is, as signed by the developer. */
    private String signed() throws Exception {
        JSONObject now = new JSONObject(release());
        HttpURLConnection connection = open(now.getString("address").replaceAll("/+$", "") + "/update.json");
        JSONObject outer;
        try (InputStream in = connection.getInputStream()) {
            outer = new JSONObject(text(in, 1 << 20));
        } finally {
            connection.disconnect();
        }
        String text = outer.getString("signed");
        Signature check = Signature.getInstance("SHA256withRSA");
        check.initVerify(KeyFactory.getInstance("RSA").generatePublic(
            new RSAPublicKeySpec(new BigInteger(now.getString("key"), 16), BigInteger.valueOf(65537))));
        check.update(text.getBytes(StandardCharsets.UTF_8));
        if (!check.verify(Base64.decode(outer.getString("signature"), Base64.DEFAULT))) throw new SecurityException("not signed");
        return text;
    }

    Pc.Reply look() {
        try {
            return new Pc.Reply(200, signed());
        } catch (SecurityException | java.security.GeneralSecurityException e) {
            return problem("The update isn't signed by the app's developer, so it was ignored.");
        } catch (Exception e) {
            return problem("The update address can't be reached right now.");
        }
    }

    private static Pc.Reply problem(String why) {
        return new Pc.Reply(400, "{\"detail\":" + JSONObject.quote(why) + "}");
    }

    Pc.Reply install() {
        if (!app.getPackageManager().canRequestPackageInstalls()) {
            app.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + app.getPackageName())));
            return problem("Allow this app to install updates, come back, and tap Update again.");
        }
        File file = new File(app.getCacheDir(), "update.apk");
        try {
            JSONObject now = new JSONObject(release());
            JSONObject next = new JSONObject(signed());
            if (next.getInt("number") <= now.getInt("number")) return problem("This is already the newest version.");
            JSONObject phone = next.getJSONObject("phone");
            HttpURLConnection connection = open(phone.getString("url"));
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try (InputStream in = new DigestInputStream(connection.getInputStream(), digest); OutputStream out = new FileOutputStream(file)) {
                byte[] part = new byte[1 << 16];
                long total = 0;
                for (int n; (n = in.read(part)) > 0; out.write(part, 0, n))
                    if ((total += n) > MOST_BYTES) throw new IOException("too big");
            } finally {
                connection.disconnect();
            }
            if (!new BigInteger(1, digest.digest()).equals(new BigInteger(phone.getString("sha256"), 16)))
                return problem("The update arrived damaged. Try again.");
            hand(file);
            return new Pc.Reply(200, "{\"ok\":true}");
        } catch (Exception e) {
            return problem("The update couldn't be downloaded. Try again later.");
        } finally {
            file.delete();
        }
    }

    /** Give the file to Android, which asks the person and then replaces the app. */
    private void hand(File file) throws IOException {
        PackageInstaller installer = app.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams how = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        how.setAppPackageName(app.getPackageName());
        int id = installer.createSession(how);
        try (PackageInstaller.Session session = installer.openSession(id)) {
            try (InputStream in = new FileInputStream(file); OutputStream out = session.openWrite("app", 0, file.length())) {
                Files.copy(in, out, null);
                session.fsync(out);
            }
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
            Intent done = new Intent(DONE).setPackage(app.getPackageName());
            session.commit(PendingIntent.getBroadcast(app, id, done, flags).getIntentSender());
        }
    }
}
