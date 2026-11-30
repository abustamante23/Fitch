package com.example.fitch;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.navigation.NavOptions;
import androidx.navigation.Navigation;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;

import okhttp3.ResponseBody;
import retrofit2.Response;

public final class ApiErrorHelper {

    private static Handler mainHandler;
    private static boolean redirectingToLogin = false;

    private ApiErrorHelper() {
    }

    private static synchronized Handler getMainHandler() {
        if (mainHandler == null) {
            mainHandler = new Handler(Looper.getMainLooper());
        }
        return mainHandler;
    }

    public static boolean isFragmentAlive(@Nullable Fragment fragment) {
        return fragment != null && fragment.isAdded() && !fragment.isDetached() && fragment.getContext() != null;
    }

    public static void runOnMainIfAlive(@Nullable Fragment fragment, @NonNull Runnable action) {
        getMainHandler().post(() -> {
            if (isFragmentAlive(fragment)) {
                action.run();
            }
        });
    }

    /**
     * Handles HTTP 401 consistently: clears invalid auth state and navigates to Login once.
     *
     * @return true if the response was 401 and handled
     */
    public static boolean handleUnauthorizedIfNeeded(@Nullable Fragment fragment, @NonNull Response<?> response) {
        if (response.code() != 401) {
            return false;
        }
        Context ctx = fragment != null ? fragment.getContext() : null;
        AuthManager.clearToken(ctx);

        if (!isFragmentAlive(fragment) || redirectingToLogin) {
            return true;
        }

        View anchor = fragment.getView();
        if (anchor == null) {
            return true;
        }

        redirectingToLogin = true;
        try {
            NavOptions navOptions = new NavOptions.Builder()
                    .setPopUpTo(R.id.nav_graph, true)
                    .build();
            Navigation.findNavController(anchor).navigate(R.id.navigation_login, null, navOptions);
        } catch (IllegalStateException ignored) {
            // Fragment was already leaving/detached from NavController
        } finally {
            getMainHandler().postDelayed(() -> redirectingToLogin = false, 500L);
        }
        return true;
    }

    public static void resetLoginRedirectGuard() {
        redirectingToLogin = false;
    }

    /**
     * Parses FastAPI error responses without exposing raw JSON or sensitive details.
     */
    @NonNull
    public static String parseErrorMessage(@NonNull Response<?> response, @NonNull String fallback) {
        int code = response.code();
        String rawBody = readErrorBody(response.errorBody());
        String parsedDetail = extractFastApiDetail(rawBody);

        if (code == 409 || containsDuplicateEmailHint(parsedDetail, rawBody)) {
            return "An account with this email already exists.";
        }
        if (code == 401) {
            return "Invalid email or password.";
        }
        if (code == 422) {
            return parsedDetail != null && !parsedDetail.isEmpty()
                    ? parsedDetail
                    : "Please check your input fields and try again.";
        }
        if (code >= 500) {
            return "Server error (" + code + "). Please try again later.";
        }
        if (parsedDetail != null && !parsedDetail.isEmpty()) {
            return parsedDetail;
        }
        return fallback + " (" + code + ").";
    }

    @NonNull
    public static String getNetworkErrorMessage(@Nullable Throwable t) {
        if (t instanceof SocketTimeoutException) {
            return "Request timed out. Please check your connection and try again.";
        }
        if (t instanceof UnknownHostException || t instanceof IOException) {
            return "Unable to reach the server. Check your internet connection.";
        }
        return "A network error occurred. Please try again.";
    }

    public static void showToastSafe(@Nullable Fragment fragment, @NonNull String message) {
        runOnMainIfAlive(fragment, () -> Toast.makeText(fragment.requireContext(), message, Toast.LENGTH_SHORT).show());
    }

    @Nullable
    private static String readErrorBody(@Nullable ResponseBody errorBody) {
        if (errorBody == null) return null;
        try {
            String body = errorBody.string();
            return body != null ? body.trim() : null;
        } catch (IOException ignored) {
            return null;
        } finally {
            errorBody.close();
        }
    }

    @Nullable
    private static String extractFastApiDetail(@Nullable String rawBody) {
        if (rawBody == null || rawBody.isEmpty()) return null;

        // FastAPI sometimes returns a plain string or a JSON object/array
        try {
            JSONObject obj = new JSONObject(rawBody);
            Object detail = obj.opt("detail");
            if (detail instanceof String) {
                return ((String) detail).trim();
            }
            if (detail instanceof JSONArray) {
                JSONArray arr = (JSONArray) detail;
                StringBuilder sb = new StringBuilder();
                for (int i = 0; i < arr.length(); i++) {
                    Object entry = arr.get(i);
                    if (entry instanceof JSONObject) {
                        String msg = ((JSONObject) entry).optString("msg", "").trim();
                        if (!msg.isEmpty()) {
                            if (sb.length() > 0) sb.append("; ");
                            sb.append(msg);
                        }
                    } else if (entry != null) {
                        String s = String.valueOf(entry).trim();
                        if (!s.isEmpty()) {
                            if (sb.length() > 0) sb.append("; ");
                            sb.append(s);
                        }
                    }
                }
                if (sb.length() > 0) return sb.toString();
            }
            String messageField = obj.optString("message", "").trim();
            if (!messageField.isEmpty()) return messageField;
        } catch (JSONException ignored) {
            // If not JSON, return plain text only if it doesn't look like raw JSON/HTML
            if (!rawBody.startsWith("{") && !rawBody.startsWith("[") && !rawBody.startsWith("<")) {
                return rawBody;
            }
        }
        return null;
    }

    private static boolean containsDuplicateEmailHint(@Nullable String detail, @Nullable String raw) {
        String combined = ((detail != null ? detail : "") + " " + (raw != null ? raw : "")).toLowerCase();
        return combined.contains("already registered")
                || combined.contains("already exists")
                || combined.contains("duplicate")
                || (combined.contains("email") && combined.contains("exists"));
    }
}
