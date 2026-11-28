package com.example.fitch;

import java.util.List;

import okhttp3.MultipartBody;
import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.Multipart;
import retrofit2.http.POST;
import retrofit2.http.PUT;
import retrofit2.http.Part;
import retrofit2.http.Path;
import retrofit2.http.Query;

public interface ApiService {
    @POST("auth/register")
    Call<UserPublic> register(@Body UserCreate body);

    @POST("auth/login")
    Call<TokenResponse> login(@Body UserLogin body);

    @GET("auth/me")
    Call<UserPublic> getMe();

    @GET("items")
    Call<List<ClothingItem>> getItems(@Query("status") String status);

    @GET("outfits")
    Call<List<OutfitRead>> getOutfits();

    @GET("items/outfits")
    Call<List<OutfitRecommendation>> getOutfitRecommendations();

    @POST("outfits")
    Call<OutfitRead> createOutfit(@Body OutfitCreate body);

    @DELETE("outfits/{id}")
    Call<Void> deleteOutfit(@Path("id") int outfitId);

    @POST("items")
    Call<ClothingItem> addItem(@Body ClothingItem item);

    @PUT("items/{id}")
    Call<ClothingItem> updateItem(@Path("id") int itemId, @Body ClothingItem item);

    @DELETE("items/{id}")
    Call<Void> deleteItem(@Path("id") int itemId);

    @Multipart
    @POST("items/{id}/image")
    Call<ImageUploadResponse> uploadItemImage(
            @Path("id") int itemId,
            @Part MultipartBody.Part file
    );

    @DELETE("items/{id}/image")
    Call<Void> deleteItemImage(@Path("id") int itemId);
}
