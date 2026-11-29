package com.zombieold.agentdash;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;

import java.io.File;
import java.io.FileNotFoundException;

/**
 * v1.10：给 APK 自更新用的最小 FileProvider。
 * 只放行本 App cacheDir 下固定文件名，不引 AndroidX，保持 APK 零依赖构建。
 */
public class AgentFileProvider extends ContentProvider {
    public static final String FILE_NAME = "agent-dash-update.apk";

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        String name = uri.getLastPathSegment();
        if (name == null || !FILE_NAME.equals(name)) {
            throw new FileNotFoundException("not allowed: " + name);
        }
        File f = new File(getContext().getCacheDir(), FILE_NAME);
        if (!f.isFile()) throw new FileNotFoundException("no update package");
        return ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection,
                        String[] selectionArgs, String sortOrder) { return null; }

    @Override
    public String getType(Uri uri) {
        return "application/vnd.android.package-archive";
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) { return null; }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) { return 0; }

    @Override
    public int update(Uri uri, ContentValues values, String selection,
                      String[] selectionArgs) { return 0; }
}
