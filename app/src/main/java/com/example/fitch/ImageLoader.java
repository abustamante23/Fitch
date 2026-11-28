package com.example.fitch;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Handler;
import android.os.Looper;
import android.util.LruCache;
import android.widget.ImageView;

import java.io.File;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import retrofit2.Retrofit;

public class ImageLoader {
    private static final int MAX_MEMORY = (int) (Runtime.getRuntime().maxMemory() / 1024);
    private static final int CACHE_SIZE = MAX_MEMORY / 8;

    private static final LruCache<String, Bitmap> memoryCache = new LruCache<String, Bitmap>(CACHE_SIZE) {
        @Override
        protected int sizeOf(String key, Bitmap bitmap) {
            return bitmap.getByteCount() / 1024;
        }
    };

    private static final ExecutorService executor = Executors.newFixedThreadPool(4);
    private static final Handler mainHandler = new Handler(Looper.getMainLooper());

    public static void loadImage(Context context, String imageUri, ImageView imageView, int placeholderResId) {
        if (imageView == null) return;

        if (imageUri == null || imageUri.trim().isEmpty()) {
            imageView.setTag(null);
            imageView.setImageResource(placeholderResId);
            return;
        }

        String targetUri = imageUri.trim();

        // 1. Check Memory Cache
        Bitmap cachedBitmap = memoryCache.get(targetUri);
        if (cachedBitmap != null) {
            imageView.setTag(targetUri);
            imageView.setImageBitmap(cachedBitmap);
            return;
        }

        // Avoid wiping out current image if view is already tagged with this exact URI
        boolean isAlreadyLoadingSameUri = targetUri.equals(imageView.getTag());
        if (!isAlreadyLoadingSameUri) {
            imageView.setTag(targetUri);
            try {
                androidx.swiperefreshlayout.widget.CircularProgressDrawable progress =
                        new androidx.swiperefreshlayout.widget.CircularProgressDrawable(context);
                progress.setStrokeWidth(5f);
                progress.setCenterRadius(24f);
                progress.setColorSchemeColors(0xFF2E7D32);
                progress.start();
                imageView.setImageDrawable(progress);
            } catch (Exception e) {
                imageView.setImageResource(placeholderResId);
            }
        }

        // 2. Asynchronous Background Loading
        executor.execute(() -> {
            Bitmap decodedBitmap = null;

            try {
                if (targetUri.startsWith("/items/") || targetUri.startsWith("http://") || targetUri.startsWith("https://")) {
                    // Fetch Remote Server Image with JWT Authentication Header
                    String fullUrl = ApiClient.getAbsoluteUrl(targetUri);
                    Retrofit retrofit = ApiClient.getClient(context);

                    // Re-use OkHttpClient configured in ApiClient (which includes JWT authInterceptor)
                    OkHttpClient client = (OkHttpClient) retrofit.callFactory();

                    Request request = new Request.Builder()
                            .url(fullUrl)
                            .build();

                    try (Response response = client.newCall(request).execute()) {
                        if (response.isSuccessful() && response.body() != null) {
                            try (InputStream is = response.body().byteStream()) {
                                decodedBitmap = BitmapFactory.decodeStream(is);
                            }
                        }
                    }
                } else {
                    // Local file path or cached URI
                    File file = new File(targetUri);
                    if (file.exists()) {
                        decodedBitmap = ImageUtils.loadOrientedBitmap(targetUri);
                    }
                }
            } catch (Exception e) {
                e.printStackTrace();
            }

            final Bitmap finalBitmap = decodedBitmap;

            // 3. Main UI Thread Callback with Recycling Check
            mainHandler.post(() -> {
                if (finalBitmap != null) {
                    memoryCache.put(targetUri, finalBitmap);
                    if (targetUri.equals(imageView.getTag())) {
                        imageView.setImageBitmap(finalBitmap);
                    }
                } else if (targetUri.equals(imageView.getTag())) {
                    imageView.setImageResource(placeholderResId);
                }
            });
        });
    }

    public static void clearCache() {
        memoryCache.evictAll();
    }
}
