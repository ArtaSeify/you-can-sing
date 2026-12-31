package local.youcansing;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

final class Files {
    interface Count { void at(long bytes); }

    private Files() {}

    /** A file's text, or "" if there isn't one. */
    static String read(File file) throws IOException {
        if (!file.exists()) return "";
        try (InputStream in = new FileInputStream(file)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            copy(in, out, null);
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    /** Replaces a file in one step, so a crash can't leave half of it. */
    static synchronized void write(File file, String text) throws IOException {
        File part = new File(file.getPath() + ".part");
        try (FileOutputStream out = new FileOutputStream(part)) {
            out.write(text.getBytes(StandardCharsets.UTF_8));
            out.getFD().sync();
        }
        if (!part.renameTo(file)) throw new IOException("can't save " + file.getName());
    }

    static void copy(InputStream in, OutputStream out, Count count) throws IOException {
        byte[] buffer = new byte[1 << 16];
        long total = 0;
        for (int size; (size = in.read(buffer)) > 0; ) {
            out.write(buffer, 0, size);
            total += size;
            if (count != null) count.at(total);
        }
    }

    static void delete(File file) {
        File[] inside = file.listFiles();
        if (inside != null) for (File f : inside) delete(f);
        file.delete();
    }
}
