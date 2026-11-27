package com.example.fitch;

import android.content.Context;
import java.util.concurrent.TimeUnit;
import okhttp3.Interceptor;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.logging.HttpLoggingInterceptor;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

public class ApiClient {
    private static final String BASE_URL = BuildConfig.BASE_URL;
    private static Retrofit retrofit = null;

    public static String getBaseUrl() {
        return BASE_URL;
    }

    public static String getAbsoluteUrl(String relativeOrAbsoluteUrl) {
        if (relativeOrAbsoluteUrl == null || relativeOrAbsoluteUrl.isEmpty()) {
            return "";
        }
        if (relativeOrAbsoluteUrl.startsWith("http://") || relativeOrAbsoluteUrl.startsWith("https://")) {
            return relativeOrAbsoluteUrl;
        }
        String baseUrl = getBaseUrl();
        if (baseUrl.endsWith("/") && relativeOrAbsoluteUrl.startsWith("/")) {
            return baseUrl + relativeOrAbsoluteUrl.substring(1);
        } else if (!baseUrl.endsWith("/") && !relativeOrAbsoluteUrl.startsWith("/")) {
            return baseUrl + "/" + relativeOrAbsoluteUrl;
        } else {
            return baseUrl + relativeOrAbsoluteUrl;
        }
    }

    public static Retrofit getClient() {
        return getClient(null);
    }

    public static Retrofit getClient(Context context) {
        AuthManager.init(context);
        if (retrofit == null) {
            HttpLoggingInterceptor logging = new HttpLoggingInterceptor();
            logging.setLevel(HttpLoggingInterceptor.Level.BODY);

            Interceptor authInterceptor = chain -> {
                Request original = chain.request();
                String token = AuthManager.getToken(null);

                if (token != null && !token.isEmpty()) {
                    Request authedRequest = original.newBuilder()
                            .header("Authorization", "Bearer " + token)
                            .build();
                    return chain.proceed(authedRequest);
                }
                return chain.proceed(original);
            };

            OkHttpClient client = new OkHttpClient.Builder()
                    .connectTimeout(30, TimeUnit.SECONDS)
                    .readTimeout(30, TimeUnit.SECONDS)
                    .writeTimeout(30, TimeUnit.SECONDS)
                    .addInterceptor(logging)
                    .addInterceptor(authInterceptor)
                    .build();

            retrofit = new Retrofit.Builder()
                    .baseUrl(BASE_URL)
                    .client(client)
                    .addConverterFactory(GsonConverterFactory.create())
                    .build();
        }
        return retrofit;
    }

    public static void resetClient() {
        retrofit = null;
    }
}
