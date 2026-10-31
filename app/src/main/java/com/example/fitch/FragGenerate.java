package com.example.fitch;

import android.app.AlertDialog;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragGenerate extends Fragment {

    private CheckBox cbTop, cbBottom, cbShoes, cbOuterwear;
    private TextView tvAvailableItems;
    private Button btnGenerateOutfit;

    private boolean isOutfitGenerated = false;
    private ArrayList<ClothingItem> currentGeneratedOutfit = new ArrayList<>();

    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (savedInstanceState != null) {
            isOutfitGenerated = savedInstanceState.getBoolean("isOutfitGenerated", false);
            ArrayList<ClothingItem> savedOutfit = (ArrayList<ClothingItem>) savedInstanceState.getSerializable("currentGeneratedOutfit");
            if (savedOutfit != null) {
                currentGeneratedOutfit = savedOutfit;
            }
        }
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean("isOutfitGenerated", isOutfitGenerated);
        outState.putSerializable("currentGeneratedOutfit", currentGeneratedOutfit);
    }

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        FrameLayout rootContainer = new FrameLayout(requireContext());
        rootContainer.setLayoutParams(new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        View inputView = inflater.inflate(R.layout.frag_generate, rootContainer, false);
        rootContainer.addView(inputView);

        cbTop = inputView.findViewById(R.id.cbTop);
        cbBottom = inputView.findViewById(R.id.cbBottom);
        cbShoes = inputView.findViewById(R.id.cbShoes);
        cbOuterwear = inputView.findViewById(R.id.cbOuterwear);
        tvAvailableItems = inputView.findViewById(R.id.tvAvailableItems);
        btnGenerateOutfit = inputView.findViewById(R.id.btnGenerateOutfit);

        fetchItemCount();

        // If an outfit was already generated before navigating away, restore the result view immediately
        if (isOutfitGenerated && !currentGeneratedOutfit.isEmpty()) {
            showGeneratedOutfitView(rootContainer, inputView, currentGeneratedOutfit);
        }

        btnGenerateOutfit.setOnClickListener(v -> {
            List<String> selectedCategories = new ArrayList<>();
            if (cbTop.isChecked()) selectedCategories.add("TOP");
            if (cbBottom.isChecked()) selectedCategories.add("BOTTOM");
            if (cbShoes.isChecked()) selectedCategories.add("SHOES");
            if (cbOuterwear.isChecked()) selectedCategories.add("OUTERWEAR");

            if (selectedCategories.isEmpty()) {
                Toast.makeText(getContext(), "Please select at least one category", Toast.LENGTH_SHORT).show();
                return;
            }

            // Fetch all items and generate an outfit combination from selected categories
            generateOutfitCombination(rootContainer, inputView, selectedCategories);
        });

        return rootContainer;
    }

    private void fetchItemCount() {
        ApiService apiService = ApiClient.getClient().create(ApiService.class);
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(Call<List<ClothingItem>> call, Response<List<ClothingItem>> response) {
                if (response.isSuccessful() && response.body() != null) {
                    int count = response.body().size();
                    if (tvAvailableItems != null) {
                        tvAvailableItems.setText(count + " items available");
                    }
                }
            }

            @Override
            public void onFailure(Call<List<ClothingItem>> call, Throwable t) {
                if (tvAvailableItems != null) {
                    tvAvailableItems.setText("Items available");
                }
            }
        });
    }

    private void generateOutfitCombination(FrameLayout rootContainer, View inputView, List<String> selectedCategories) {
        ApiService apiService = ApiClient.getClient().create(ApiService.class);
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(Call<List<ClothingItem>> call, Response<List<ClothingItem>> response) {
                if (response.isSuccessful() && response.body() != null) {
                    List<ClothingItem> allItems = response.body();
                    List<ClothingItem> chosenOutfit = new ArrayList<>();

                    // Pick one random item for each selected category
                    for (String category : selectedCategories) {
                        List<ClothingItem> categoryPool = new ArrayList<>();
                        for (ClothingItem item : allItems) {
                            if (item.getCategory() != null && item.getCategory().equalsIgnoreCase(category)) {
                                categoryPool.add(item);
                            }
                        }

                        if (!categoryPool.isEmpty()) {
                            Collections.shuffle(categoryPool);
                            chosenOutfit.add(categoryPool.get(0)); // Pick first random item
                        }
                    }

                    if (chosenOutfit.isEmpty()) {
                        Toast.makeText(getContext(), "No items found for the selected categories!", Toast.LENGTH_SHORT).show();
                        return;
                    }

                    isOutfitGenerated = true;
                    currentGeneratedOutfit = new ArrayList<>(chosenOutfit);

                    showGeneratedOutfitView(rootContainer, inputView, currentGeneratedOutfit);

                } else {
                    Toast.makeText(getContext(), "Failed to fetch wardrobe items", Toast.LENGTH_SHORT).show();
                }
            }

            @Override
            public void onFailure(Call<List<ClothingItem>> call, Throwable t) {
                Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
            }
        });
    }

    private void showGeneratedOutfitView(FrameLayout rootContainer, View inputView, List<ClothingItem> chosenOutfit) {
        View resultView = LayoutInflater.from(getContext()).inflate(R.layout.frag_generated_outfit, rootContainer, false);
        inputView.setVisibility(View.GONE);
        rootContainer.addView(resultView);

        TextView btnBack = resultView.findViewById(R.id.btnBack);
        LinearLayout containerItems = resultView.findViewById(R.id.containerOutfitItems);
        Button btnSaveOutfit = resultView.findViewById(R.id.btnSaveOutfit);

        View.OnClickListener returnAction = v -> {
            isOutfitGenerated = false;
            currentGeneratedOutfit.clear();
            rootContainer.removeView(resultView);
            inputView.setVisibility(View.VISIBLE);
        };

        btnBack.setOnClickListener(returnAction);

        // Populate generated item cards
        for (ClothingItem item : chosenOutfit) {
            View cardView = LayoutInflater.from(getContext()).inflate(R.layout.item_generated_card, containerItems, false);
            TextView tvName = cardView.findViewById(R.id.tvItemName);
            TextView tvCat = cardView.findViewById(R.id.tvItemCategory);
            ImageView imgIcon = cardView.findViewById(R.id.imgItemIcon);

            tvName.setText(item.getItemName());
            tvCat.setText(item.getCategory());

            if (item.getImageUri() != null && !item.getImageUri().isEmpty()) {
                try {
                    Bitmap bmp = BitmapFactory.decodeFile(item.getImageUri());
                    if (bmp != null) {
                        imgIcon.setImageBitmap(bmp);
                    }
                } catch (Exception e) {
                    e.printStackTrace();
                }
            }

            containerItems.addView(cardView);
        }

        btnSaveOutfit.setOnClickListener(v -> {
            List<Integer> itemIds = new ArrayList<>();
            for (ClothingItem item : chosenOutfit) {
                itemIds.add(item.getId());
            }

            // Prompt for outfit name (defaulting to "My Outfit")
            EditText input = new EditText(requireContext());
            input.setText("My Outfit");
            input.setSelection(input.getText().length());

            new AlertDialog.Builder(requireContext())
                    .setTitle("Save Outfit")
                    .setMessage("Enter outfit name:")
                    .setView(input)
                    .setPositiveButton("Save", (dialog, which) -> {
                        String outfitName = input.getText().toString().trim();
                        if (outfitName.isEmpty()) {
                            outfitName = "My Outfit";
                        }

                        ApiService apiService = ApiClient.getClient().create(ApiService.class);
                        apiService.createOutfit(new OutfitCreate(outfitName, itemIds)).enqueue(new Callback<OutfitRead>() {
                            @Override
                            public void onResponse(Call<OutfitRead> call, Response<OutfitRead> response) {
                                if (response.isSuccessful()) {
                                    Toast.makeText(getContext(), "Outfit saved successfully!", Toast.LENGTH_SHORT).show();
                                    isOutfitGenerated = false;
                                    currentGeneratedOutfit.clear();
                                    rootContainer.removeView(resultView);
                                    inputView.setVisibility(View.VISIBLE);
                                } else {
                                    Toast.makeText(getContext(), "Failed to save outfit: " + response.code(), Toast.LENGTH_SHORT).show();
                                }
                            }

                            @Override
                            public void onFailure(Call<OutfitRead> call, Throwable t) {
                                Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                            }
                        });
                    })
                    .setNegativeButton("Cancel", null)
                    .show();
        });
    }
}
