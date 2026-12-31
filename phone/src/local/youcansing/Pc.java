package local.youcansing;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import javax.crypto.Mac;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * The connection to the app on the PC. It's encrypted, and only ever with the PC's own certificate, which
 * this phone learns while pairing (see youcansing/phone.py). No authority vouches for a PC at home.
 */
final class Pc {
    /** The PC can't be reached at any address we know. */
    static final class Away extends IOException {
        Away() { super("away"); }
    }

    /** The PC answers, but its app is from before the link was encrypted. */
    static final class OldPc extends IOException {
        OldPc() { super("old"); }
    }

    static final class Reply {
        final int status;
        final String text;

        Reply(int status, String text) {
            this.status = status;
            this.text = text;
        }
    }

    interface Progress { void at(long bytes, long total); }

    private static final int CONNECT_MS = 2500;
    private static final int ROUNDS = 200_000;
    private static final Reply OLD = new Reply(400, "{\"detail\":\"Update You Can Sing! on your PC first. The new version encrypts what this phone sends to it.\"}");
    private static final int READ_MS = 180_000; // changing the key of a long song takes a while

    private final File file;
    private JSONObject saved; // {id, key, pc, hosts, port, certificate}, or null when not connected
    private volatile String base; // the address that worked last

    Pc(File file) {
        this.file = file;
        try {
            String text = Files.read(file);
            saved = text.isEmpty() ? null : new JSONObject(text);
        } catch (Exception e) {
            saved = null;
        }
    }

    synchronized String name() { return saved == null ? "" : saved.optString("pc"); }

    synchronized void forget() {
        saved = null;
        base = null;
        file.delete();
    }

    /** Swap the code shown on the PC for a key. Returns the PC's answer without the key. */
    Reply pair(JSONArray hosts, int port, String code) throws Exception {
        String phone = android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL;
        String found = firstThatAnswers(hosts, "https", port + 1, base -> {
            Reply reply = send(open(base + "/hosts", "GET", null, 5000, new Trust(null)), null);
            return reply.status == 200 && new JSONObject(reply.text).has("hosts");
        });
        if (found == null) {
            boolean old = firstThatAnswers(hosts, "http", port, base -> send(open(base + "/hosts", "GET", null, 5000, null), null).status == 200) != null;
            return old ? OLD : new Reply(0, "");
        }
        // Whoever answers may be anybody. Both sides show they know the code along with the certificate they
        // see, so someone in between, with a certificate of their own, can't pass either one on.
        Trust first = new Trust(null);
        send(open(found + "/hosts", "GET", null, 5000, first), null);
        String certificate = first.seen;
        Trust trust = new Trust(certificate);
        String nonce = random();
        String plain = code.toUpperCase(java.util.Locale.ROOT).replaceAll("[^A-Z0-9]", "");
        if (plain.isEmpty()) return new Reply(400, "{\"detail\":\"Type the code your PC shows.\"}");
        byte[] secret = SecretKeyFactory.getInstance("PBKDF2withHmacSHA256")
            .generateSecret(new PBEKeySpec(plain.toCharArray(), bytes(nonce), ROUNDS, 256)).getEncoded();
        byte[] body = bytes(new JSONObject().put("nonce", nonce).put("proof", prove(secret, "phone " + certificate))
            .put("name", phone.length() > 60 ? phone.substring(0, 60) : phone).toString());
        Reply reply = send(open(found + "/pair", "POST", null, 15_000, trust), body);
        if (reply.status != 200) return reply;
        JSONObject answer = new JSONObject(reply.text);
        if (!same(prove(secret, "pc " + certificate), answer.optString("proof"))) return new Reply(0, "");
        JSONObject keep = new JSONObject().put("certificate", certificate);
        for (String name : new String[] {"id", "key", "pc", "hosts", "port"}) keep.put(name, answer.get(name));
        // The address just used may be one the PC doesn't know about itself.
        String host = new URL(found).getHost();
        if (!answer.getJSONArray("hosts").toString().contains("\"" + host + "\"")) keep.getJSONArray("hosts").put(host);
        keep(keep, found);
        answer.remove("key");
        answer.remove("proof");
        return new Reply(200, answer.toString());
    }

    private synchronized void keep(JSONObject link, String at) throws IOException {
        Files.write(file, link.toString());
        saved = link;
        base = at;
    }

    /** Accepts one certificate only, by its fingerprint. Without one, accepts any and says what it saw. */
    private static final class Trust implements X509TrustManager {
        final String wanted;
        volatile String seen;
        private SSLSocketFactory sockets;

        Trust(String wanted) { this.wanted = wanted; }

        @Override
        public void checkServerTrusted(X509Certificate[] chain, String how) throws CertificateException {
            try {
                seen = hex(MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded()));
            } catch (java.security.NoSuchAlgorithmException e) {
                throw new CertificateException(e);
            }
            if (wanted != null && !same(wanted, seen)) throw new CertificateException("not our PC");
        }

        @Override public void checkClientTrusted(X509Certificate[] chain, String how) throws CertificateException { throw new CertificateException(); }

        @Override public X509Certificate[] getAcceptedIssuers() { return new X509Certificate[0]; }

        synchronized SSLSocketFactory sockets() throws IOException {
            try {
                if (sockets == null) {
                    SSLContext context = SSLContext.getInstance("TLS");
                    context.init(null, new TrustManager[] {this}, null);
                    sockets = context.getSocketFactory();
                }
                return sockets;
            } catch (java.security.GeneralSecurityException e) {
                throw new IOException(e);
            }
        }
    }

    private Trust pinned;

    /** Trusts only the PC this phone is paired with. */
    private synchronized Trust trust() throws IOException {
        String certificate = saved == null ? "" : saved.optString("certificate");
        if (certificate.isEmpty()) throw new Away();
        if (pinned == null || !pinned.wanted.equals(certificate)) pinned = new Trust(certificate);
        return pinned;
    }

    private interface Check { boolean ok(String base) throws Exception; }

    private static String firstThatAnswers(JSONArray hosts, String scheme, int port, Check check) throws Exception {
        ExecutorService pool = Executors.newCachedThreadPool();
        try {
            ExecutorCompletionService<String> race = new ExecutorCompletionService<>(pool);
            int count = hosts.length();
            for (int i = 0; i < count; i++) {
                String host = hosts.getString(i);
                String base = scheme + "://" + host + ":" + port;
                race.submit(() -> near(host) && check.ok(base) ? base : null);
            }
            long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(8);
            for (int i = 0; i < count; i++) {
                Future<String> done = race.poll(end - System.nanoTime(), TimeUnit.NANOSECONDS);
                if (done == null) return null;
                try {
                    if (done.get() != null) return done.get();
                } catch (Exception ignored) {
                    // This address doesn't answer; another one might.
                }
            }
            return null;
        } finally {
            pool.shutdownNow();
        }
    }

    /** Whether an address is at home. A link from a website mustn't connect the phone to somewhere else. */
    private static boolean near(String host) throws IOException {
        for (InetAddress address : InetAddress.getAllByName(host)) {
            byte[] raw = address.getAddress();
            boolean shared = raw.length == 4 && raw[0] == 100 && (raw[1] & 0xC0) == 64; // private networks like Tailscale
            boolean local = raw.length == 16 && (raw[0] & 0xFE) == 0xFC;
            if (!(address.isSiteLocalAddress() || address.isLinkLocalAddress() || address.isLoopbackAddress() || shared || local)) return false;
        }
        return true;
    }

    /** The PC's address. Another computer there couldn't show the PC's certificate, so our key never goes to it. */
    private String base() throws Exception {
        String known = base;
        if (known != null) return known;
        JSONObject pc;
        synchronized (this) { pc = saved; }
        if (pc == null) throw new Away();
        if (pc.optString("certificate").isEmpty()) pc = secure();
        Trust trust = trust();
        String found = firstThatAnswers(pc.getJSONArray("hosts"), "https", pc.getInt("port") + 1,
            base -> send(open(base + "/hosts", "GET", null, 5000, trust), null).status == 200);
        if (found == null) throw new Away();
        base = found;
        return found;
    }

    /** Moves a link from before it was encrypted over: learns the PC's certificate, and gets a key nobody has overheard. */
    private synchronized JSONObject secure() throws Exception {
        JSONObject pc = saved;
        if (pc == null) throw new Away();
        if (!pc.optString("certificate").isEmpty()) return pc; // another request just did it
        String nonce = random();
        String path = "/hello?phone=" + URLEncoder.encode(pc.getString("id"), "UTF-8") + "&nonce=" + nonce;
        byte[] shared = bytes(hex(MessageDigest.getInstance("SHA-256").digest(bytes(pc.getString("key")))));
        boolean[] old = {false};
        String[] certificate = {null};
        String at = firstThatAnswers(pc.getJSONArray("hosts"), "http", pc.getInt("port"), base -> {
            Reply reply = send(open(base + path, "GET", null, 5000, null), null);
            if (reply.status != 200) return false;
            JSONObject answer = new JSONObject(reply.text);
            String theirs = answer.optString("certificate");
            if (theirs.isEmpty()) old[0] = true;
            if (theirs.isEmpty() || !same(prove(shared, "hello " + nonce + " " + theirs), answer.optString("proof"))) return false;
            synchronized (certificate) { certificate[0] = theirs; }
            return true;
        });
        if (at == null) throw old[0] ? new OldPc() : new Away();
        String found = "https://" + new URL(at).getHost() + ":" + (pc.getInt("port") + 1);
        Reply reply = send(open(found + "/renew", "POST", pc.getString("key"), 15_000, new Trust(certificate[0])), new byte[0]);
        if (reply.status != 200) throw new Away();
        JSONObject link = new JSONObject(pc.toString()).put("certificate", certificate[0]).put("key", new JSONObject(reply.text).getString("key"));
        keep(link, found);
        return link;
    }

    private static String random() {
        byte[] random = new byte[16];
        new SecureRandom().nextBytes(random);
        return hex(random);
    }

    private static String prove(byte[] secret, String words) throws java.security.GeneralSecurityException {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret, "HmacSHA256"));
        return hex(mac.doFinal(bytes(words)));
    }

    private static boolean same(String a, String b) { return MessageDigest.isEqual(bytes(a), bytes(b)); }

    private synchronized String key() { return saved == null ? "" : saved.optString("key"); }

    private static HttpURLConnection open(String url, String method, String key, int readMs, Trust trust) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(url).openConnection();
        if (trust != null) {
            ((HttpsURLConnection) connection).setSSLSocketFactory(trust.sockets());
            ((HttpsURLConnection) connection).setHostnameVerifier((host, session) -> true); // the certificate itself is checked instead
        } else if (key != null) {
            throw new IOException("the key is never sent unencrypted");
        }
        connection.setConnectTimeout(CONNECT_MS);
        connection.setReadTimeout(readMs);
        connection.setInstanceFollowRedirects(false);
        connection.setUseCaches(false);
        if (key != null) connection.setRequestProperty("Authorization", "Bearer " + key);
        connection.setRequestMethod(method);
        return connection;
    }

    private static Reply send(HttpURLConnection connection, byte[] body) throws IOException {
        try {
            if (body != null) {
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json");
                connection.setFixedLengthStreamingMode(body.length);
                try (OutputStream out = connection.getOutputStream()) { out.write(body); }
            }
            return reply(connection);
        } finally {
            connection.disconnect();
        }
    }

    private static Reply reply(HttpURLConnection connection) throws IOException {
        int status = connection.getResponseCode();
        InputStream in = status < 400 ? connection.getInputStream() : connection.getErrorStream();
        if (in == null) return new Reply(status, "");
        try (InputStream stream = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            Files.copy(stream, out, null);
            return new Reply(status, new String(out.toByteArray(), StandardCharsets.UTF_8));
        }
    }

    private interface Work<T> { T on(String base) throws Exception; }

    /** Runs work against the PC. If the address stopped working, finds a new one and, if safe, tries again. */
    private <T> T reach(boolean repeat, Work<T> work) throws Exception {
        boolean checked = base == null;
        String at = base();
        try {
            return work.on(at);
        } catch (IOException e) {
            base = null;
            boolean unsent = e instanceof java.net.ConnectException || e instanceof java.net.NoRouteToHostException
                || (e instanceof java.net.SocketTimeoutException && String.valueOf(e.getMessage()).contains("connect"));
            if (checked || !(repeat || unsent)) throw e;
            return work.on(base());
        }
    }

    Reply call(String method, String path, String json) {
        try {
            byte[] body = json.isEmpty() ? null : bytes(json);
            return reach(method.equals("GET"), at -> send(open(at + path, method, key(), READ_MS, trust()), body));
        } catch (OldPc e) {
            return OLD;
        } catch (Exception e) {
            return new Reply(0, "");
        }
    }

    /** Saves an answer in a file. Returns the status; the file only appears if it is 200. */
    int download(String path, File target, Progress progress) throws Exception {
        return reach(true, at -> {
            HttpURLConnection connection = open(at + path, "GET", key(), READ_MS, trust());
            File part = new File(target.getPath() + "." + Thread.currentThread().getId() + ".part");
            try {
                int status = connection.getResponseCode();
                if (status != 200) return status;
                long total = connection.getContentLengthLong();
                try (InputStream in = connection.getInputStream(); FileOutputStream out = new FileOutputStream(part)) {
                    Files.copy(in, out, progress == null ? null : bytes -> progress.at(bytes, total));
                }
                if (total >= 0 && part.length() != total) throw new IOException("cut short");
                if (!part.renameTo(target)) throw new IOException("can't save");
                return 200;
            } finally {
                part.delete();
                connection.disconnect();
            }
        });
    }

    interface Source { InputStream open() throws IOException; }

    /** Sends one file the way a web form does. */
    Reply upload(String path, String name, Source source) {
        try (InputStream test = source.open()) {
            test.read();
        } catch (Exception e) {
            return new Reply(400, "{\"detail\":\"That file couldn't be read. If it's kept online, download it to your phone first.\"}");
        }
        try {
            return reach(false, at -> {
                HttpURLConnection connection = open(at + path, "POST", key(), READ_MS, trust());
                try {
                    String edge = "----" + Long.toHexString(new SecureRandom().nextLong());
                    connection.setDoOutput(true);
                    connection.setChunkedStreamingMode(1 << 16);
                    connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=" + edge);
                    String safe = name.replaceAll("[\\p{Cntrl}\"\\\\]", "_");
                    try (InputStream in = source.open(); OutputStream out = connection.getOutputStream()) {
                        out.write(bytes("--" + edge + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"" + safe
                            + "\"\r\nContent-Type: application/octet-stream\r\n\r\n"));
                        Files.copy(in, out, null);
                        out.write(bytes("\r\n--" + edge + "--\r\n"));
                    }
                    return reply(connection);
                } finally {
                    connection.disconnect();
                }
            });
        } catch (OldPc e) {
            return OLD;
        } catch (Exception e) {
            return new Reply(0, "");
        }
    }

    private static byte[] bytes(String text) { return text.getBytes(StandardCharsets.UTF_8); }

    private static String hex(byte[] data) {
        StringBuilder text = new StringBuilder();
        for (byte b : data) text.append(String.format("%02x", b));
        return text.toString();
    }
}
