package com.example.fitch;

import java.util.List;
import retrofit2.Call;
import retrofit2.http.Body;
import retrofit2.http.DELETE;
import retrofit2.http.GET;
import retrofit2.http.POST;
import retrofit2.http.PUT;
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
}
