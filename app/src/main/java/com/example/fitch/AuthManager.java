package com.example.fitch;

import android.content.Context;
import android.content.SharedPreferences;

public class AuthManager {
    private static final String PREF_NAME = "FitchAuth";
    private static final String KEY_TOKEN = "jwt_token";
    private static Context appContext;

    public static void init(Context context) {
        if (context != null) {
            appContext = context.getApplicationContext();
        }
    }

    public static void saveToken(Context context, String token) {
        init(context);
        Context ctx = appContext != null ? appContext : (context != null ? context.getApplicationContext() : null);
        if (ctx == null) return;
        SharedPreferences prefs = ctx.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE);
        prefs.edit().putString(KEY_TOKEN, token).apply();
    }

    public static String getToken(Context context) {
        init(context);
        Context ctx = appContext != null ? appContext : (context != null ? context.getApplicationContext() : null);
        if (ctx == null) return null;
        SharedPreferences prefs = ctx.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE);
        return prefs.getString(KEY_TOKEN, null);
    }

    public static void clearToken(Context context) {
        init(context);
        Context ctx = appContext != null ? appContext : (context != null ? context.getApplicationContext() : null);
        if (ctx == null) return;
        SharedPreferences prefs = ctx.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE);
        prefs.edit().remove(KEY_TOKEN).apply();
    }
}
