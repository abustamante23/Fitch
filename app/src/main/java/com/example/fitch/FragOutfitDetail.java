package com.example.fitch;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.navigation.Navigation;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragOutfitDetail extends Fragment {

    private int outfitId;
    private String outfitName;
    private String createdAt;
    private ArrayList<Integer> itemIds = new ArrayList<>();
    private final Map<Integer, ClothingItem> itemMap = new HashMap<>();

    private TextView tvDetailOutfitName;
    private TextView tvDetailDate;
    private TextView tvDetailItemsBulletList;
    private LinearLayout containerDetailThumbnails;

    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (getArguments() != null) {
            outfitId = getArguments().getInt("outfit_id", -1);
            outfitName = getArguments().getString("outfit_name", "Outfit");
            createdAt = getArguments().getString("created_at", "");
            ArrayList<Integer> argsIds = getArguments().getIntegerArrayList("item_ids");
            if (argsIds != null) {
                itemIds = argsIds;
            }
        }
        if (savedInstanceState != null) {
            outfitName = savedInstanceState.getString("outfit_name_state", outfitName);
        }
    }

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_outfit_detail, container, false);

        tvDetailOutfitName = view.findViewById(R.id.tvDetailOutfitName);
        tvDetailDate = view.findViewById(R.id.tvDetailDate);
        tvDetailItemsBulletList = view.findViewById(R.id.tvDetailItemsBulletList);
        containerDetailThumbnails = view.findViewById(R.id.containerDetailThumbnails);

        tvDetailOutfitName.setText(outfitName);
        String formattedDate = AdaptOutfits.formatOutfitDate(createdAt);
        tvDetailDate.setText(formattedDate.isEmpty() ? "" : "Saved " + formattedDate);

        TextView btnBackDetail = view.findViewById(R.id.btnBackDetail);
        TextView btnRenameOutfit = view.findViewById(R.id.btnRenameOutfit);
        TextView btnDeleteOutfitDetail = view.findViewById(R.id.btnDeleteOutfitDetail);

        btnBackDetail.setOnClickListener(v -> Navigation.findNavController(v).popBackStack());

        btnRenameOutfit.setOnClickListener(v -> showRenameDialog(v));

        btnDeleteOutfitDetail.setOnClickListener(v -> {
            new AlertDialog.Builder(requireContext())
                    .setTitle("Delete Outfit")
                    .setMessage("Are you sure you want to delete " + outfitName + "?")
                    .setPositiveButton("Delete", (dialog, which) -> deleteOutfit(v))
                    .setNegativeButton("Cancel", null)
                    .show();
        });

        loadItemsAndRender();

        return view;
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putString("outfit_name_state", outfitName);
    }

    private void loadItemsAndRender() {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(@NonNull Call<List<ClothingItem>> call, @NonNull Response<List<ClothingItem>> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragOutfitDetail.this, response)) {
                    return;
                }
                if (response.isSuccessful() && response.body() != null) {
                    itemMap.clear();
                    for (ClothingItem item : response.body()) {
                        itemMap.put(item.getId(), item);
                    }
                }
                if (isAdded()) {
                    renderOutfitItems();
                }
            }

            @Override
            public void onFailure(@NonNull Call<List<ClothingItem>> call, @NonNull Throwable t) {
                ApiErrorHelper.showToastSafe(FragOutfitDetail.this, ApiErrorHelper.getNetworkErrorMessage(t));
                if (isAdded()) {
                    renderOutfitItems();
                }
            }
        });
    }

    private void renderOutfitItems() {
        containerDetailThumbnails.removeAllViews();
        StringBuilder bullets = new StringBuilder();

        int sizePx = (int) (56 * getResources().getDisplayMetrics().density);
        int marginPx = (int) (10 * getResources().getDisplayMetrics().density);

        for (int i = 0; i < itemIds.size(); i++) {
            int id = itemIds.get(i);
            ClothingItem item = itemMap.get(id);
            String label = (item != null && item.getItemName() != null)
                    ? item.getItemName()
                    : "Item #" + id;

            bullets.append("• ").append(label);
            if (i < itemIds.size() - 1) {
                bullets.append("\n");
            }

            ImageView thumb = new ImageView(requireContext());
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(sizePx, sizePx);
            if (i < itemIds.size() - 1) {
                params.setMarginEnd(marginPx);
            }
            thumb.setLayoutParams(params);
            thumb.setScaleType(ImageView.ScaleType.CENTER_CROP);
            thumb.setBackgroundColor(0xFFEBF1F5);
            thumb.setImageResource(android.R.drawable.ic_menu_gallery);

            if (item != null && item.getImageUri() != null && !item.getImageUri().isEmpty()) {
                ImageLoader.loadImage(getContext(), item.getImageUri(), thumb, R.mipmap.camera_icon);
            } else {
                thumb.setImageResource(R.mipmap.camera_icon);
            }

            containerDetailThumbnails.addView(thumb);
        }

        tvDetailItemsBulletList.setText(bullets.toString());
    }

    private void showRenameDialog(View anchorView) {
        EditText input = new EditText(requireContext());
        input.setText(outfitName);
        input.setSelection(input.getText().length());

        new AlertDialog.Builder(requireContext())
                .setTitle("Rename Outfit")
                .setView(input)
                .setPositiveButton("Save", (dialog, which) -> {
                    String updatedName = input.getText().toString().trim();
                    if (!updatedName.isEmpty()) {
                        outfitName = updatedName;
                        tvDetailOutfitName.setText(outfitName);
                        ApiErrorHelper.showToastSafe(FragOutfitDetail.this, "Outfit renamed to " + outfitName);
                    }
                })
                .setNegativeButton("Cancel", null)
                .show();
    }

    private void deleteOutfit(View anchorView) {
        if (outfitId == -1) return;
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.deleteOutfit(outfitId).enqueue(new Callback<Void>() {
            @Override
            public void onResponse(@NonNull Call<Void> call, @NonNull Response<Void> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragOutfitDetail.this, response)) {
                    return;
                }
                if (response.isSuccessful() && isAdded()) {
                    ApiErrorHelper.showToastSafe(FragOutfitDetail.this, "Outfit deleted");
                    Navigation.findNavController(anchorView).popBackStack();
                } else if (isAdded()) {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Failed to delete outfit");
                    ApiErrorHelper.showToastSafe(FragOutfitDetail.this, errorMsg);
                }
            }

            @Override
            public void onFailure(@NonNull Call<Void> call, @NonNull Throwable t) {
                ApiErrorHelper.showToastSafe(FragOutfitDetail.this, ApiErrorHelper.getNetworkErrorMessage(t));
            }
        });
    }
}
