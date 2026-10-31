package com.example.fitch;

import android.app.AlertDialog;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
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
import androidx.cardview.widget.CardView;
import androidx.fragment.app.Fragment;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragGenerate extends Fragment {

    private CheckBox cbTop, cbBottom, cbShoes, cbOuterwear;
    private TextView tvAvailableItems;
    private Button btnGenerateOutfit;

    private boolean isOutfitGenerated = false;
    private ArrayList<ClothingItem> currentOutfitItems = new ArrayList<>();
    private Set<Integer> selectedItemIds = new HashSet<>();
    private List<ClothingItem> allWardrobeItems = new ArrayList<>();

    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (savedInstanceState != null) {
            isOutfitGenerated = savedInstanceState.getBoolean("isOutfitGenerated", false);
            ArrayList<ClothingItem> savedOutfit = (ArrayList<ClothingItem>) savedInstanceState.getSerializable("currentOutfitItems");
            if (savedOutfit != null) {
                currentOutfitItems = savedOutfit;
            }
            ArrayList<Integer> savedSelected = (ArrayList<Integer>) savedInstanceState.getSerializable("selectedItemIds");
            if (savedSelected != null) {
                selectedItemIds = new HashSet<>(savedSelected);
            }
        }
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean("isOutfitGenerated", isOutfitGenerated);
        outState.putSerializable("currentOutfitItems", currentOutfitItems);
        outState.putSerializable("selectedItemIds", new ArrayList<>(selectedItemIds));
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

        fetchItemCountAndWardrobe();

        // If an outfit was already generated before navigating away, restore the result view immediately
        if (isOutfitGenerated && !currentOutfitItems.isEmpty()) {
            showGeneratedOutfitView(rootContainer, inputView);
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

    private void fetchItemCountAndWardrobe() {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(Call<List<ClothingItem>> call, Response<List<ClothingItem>> response) {
                if (response.isSuccessful() && response.body() != null) {
                    allWardrobeItems = response.body();
                    int count = allWardrobeItems.size();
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
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(Call<List<ClothingItem>> call, Response<List<ClothingItem>> response) {
                if (response.isSuccessful() && response.body() != null) {
                    allWardrobeItems = response.body();
                    List<ClothingItem> chosenOutfit = new ArrayList<>();

                    // Check if any selected category has 0 items in the wardrobe
                    for (String category : selectedCategories) {
                        List<ClothingItem> categoryPool = new ArrayList<>();
                        for (ClothingItem item : allWardrobeItems) {
                            if (item.getCategory() != null && item.getCategory().equalsIgnoreCase(category)) {
                                categoryPool.add(item);
                            }
                        }

                        if (categoryPool.isEmpty()) {
                            Toast.makeText(getContext(), "No items found for category: " + category + ". Please add items first!", Toast.LENGTH_LONG).show();
                            return;
                        }
                    }

                    // Pick one random item for each selected category
                    for (String category : selectedCategories) {
                        List<ClothingItem> categoryPool = new ArrayList<>();
                        for (ClothingItem item : allWardrobeItems) {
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
                    currentOutfitItems = new ArrayList<>(chosenOutfit);
                    selectedItemIds.clear();

                    showGeneratedOutfitView(rootContainer, inputView);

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

    private void showGeneratedOutfitView(FrameLayout rootContainer, View inputView) {
        View resultView = LayoutInflater.from(getContext()).inflate(R.layout.frag_generated_outfit, rootContainer, false);
        inputView.setVisibility(View.GONE);
        rootContainer.addView(resultView);

        TextView btnBack = resultView.findViewById(R.id.btnBack);
        LinearLayout containerItems = resultView.findViewById(R.id.containerOutfitItems);
        Button btnRegenerateAll = resultView.findViewById(R.id.btnRegenerateAll);
        Button btnRegenerateSelected = resultView.findViewById(R.id.btnRegenerateSelected);
        Button btnSaveOutfit = resultView.findViewById(R.id.btnSaveOutfit);

        View.OnClickListener returnAction = v -> {
            isOutfitGenerated = false;
            currentOutfitItems.clear();
            selectedItemIds.clear();
            rootContainer.removeView(resultView);
            inputView.setVisibility(View.VISIBLE);
        };

        btnBack.setOnClickListener(returnAction);

        // Initial render of cards
        renderCards(containerItems);

        // Regenerate All: re-picks a random item for every category
        btnRegenerateAll.setOnClickListener(v -> {
            if (allWardrobeItems.isEmpty()) {
                Toast.makeText(getContext(), "No wardrobe items available for regeneration", Toast.LENGTH_SHORT).show();
                return;
            }

            List<ClothingItem> newOutfit = new ArrayList<>();
            for (ClothingItem currentItem : currentOutfitItems) {
                String category = currentItem.getCategory();
                List<ClothingItem> categoryPool = new ArrayList<>();
                for (ClothingItem item : allWardrobeItems) {
                    if (item.getCategory() != null && item.getCategory().equalsIgnoreCase(category)) {
                        categoryPool.add(item);
                    }
                }

                if (!categoryPool.isEmpty()) {
                    if (categoryPool.size() > 1) {
                        List<ClothingItem> filtered = new ArrayList<>();
                        for (ClothingItem item : categoryPool) {
                            if (item.getId() != currentItem.getId()) {
                                filtered.add(item);
                            }
                        }
                        if (!filtered.isEmpty()) {
                            Collections.shuffle(filtered);
                            newOutfit.add(filtered.get(0));
                        } else {
                            newOutfit.add(categoryPool.get(0));
                        }
                    } else {
                        newOutfit.add(categoryPool.get(0));
                    }
                } else {
                    newOutfit.add(currentItem);
                }
            }

            currentOutfitItems = new ArrayList<>(newOutfit);
            selectedItemIds.clear();
            renderCards(containerItems);
            Toast.makeText(getContext(), "Regenerated all items", Toast.LENGTH_SHORT).show();
        });

        // Regenerate Selected: for each selected item, picks a new random item from its category pool
        btnRegenerateSelected.setOnClickListener(v -> {
            if (selectedItemIds.isEmpty()) {
                Toast.makeText(getContext(), "Please select at least one item to regenerate", Toast.LENGTH_SHORT).show();
                return;
            }
            if (allWardrobeItems.isEmpty()) {
                Toast.makeText(getContext(), "No wardrobe items available", Toast.LENGTH_SHORT).show();
                return;
            }

            List<ClothingItem> updatedOutfit = new ArrayList<>();
            for (ClothingItem currentItem : currentOutfitItems) {
                if (selectedItemIds.contains(currentItem.getId())) {
                    String category = currentItem.getCategory();
                    List<ClothingItem> categoryPool = new ArrayList<>();
                    for (ClothingItem item : allWardrobeItems) {
                        if (item.getCategory() != null && item.getCategory().equalsIgnoreCase(category)) {
                            categoryPool.add(item);
                        }
                    }

                    if (!categoryPool.isEmpty()) {
                        List<ClothingItem> filtered = new ArrayList<>();
                        for (ClothingItem item : categoryPool) {
                            if (item.getId() != currentItem.getId()) {
                                filtered.add(item);
                            }
                        }
                        if (!filtered.isEmpty()) {
                            Collections.shuffle(filtered);
                            updatedOutfit.add(filtered.get(0));
                        } else {
                            updatedOutfit.add(categoryPool.get(0));
                        }
                    } else {
                        updatedOutfit.add(currentItem);
                    }
                } else {
                    updatedOutfit.add(currentItem);
                }
            }

            currentOutfitItems = new ArrayList<>(updatedOutfit);
            selectedItemIds.clear();
            renderCards(containerItems);
            Toast.makeText(getContext(), "Regenerated selected items", Toast.LENGTH_SHORT).show();
        });

        // Save Outfit: prompts for outfit name and calls apiService.createOutfit(...)
        btnSaveOutfit.setOnClickListener(v -> {
            List<Integer> itemIds = new ArrayList<>();
            for (ClothingItem item : currentOutfitItems) {
                itemIds.add(item.getId());
            }

            EditText input = new EditText(requireContext());
            input.setText("My Outfit");
            input.setSelection(input.getText().length());

            new AlertDialog.Builder(requireContext())
                    .setTitle("Save Outfit")
                    .setMessage("Enter outfit name:")
                    .setView(input)
                    .setPositiveButton("Save", (dialog, which) -> {
                        String rawName = input.getText().toString().trim();
                        String outfitName = rawName.isEmpty() ? "My Outfit" : rawName;

                        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
                        apiService.createOutfit(new OutfitCreate(outfitName, itemIds)).enqueue(new Callback<OutfitRead>() {
                            @Override
                            public void onResponse(Call<OutfitRead> call, Response<OutfitRead> response) {
                                if (response.isSuccessful()) {
                                    Toast.makeText(getContext(), "Outfit saved successfully!", Toast.LENGTH_SHORT).show();
                                    isOutfitGenerated = false;
                                    currentOutfitItems.clear();
                                    selectedItemIds.clear();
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

    private void renderCards(LinearLayout containerItems) {
        containerItems.removeAllViews();
        for (ClothingItem item : currentOutfitItems) {
            CardView cardView = (CardView) LayoutInflater.from(getContext()).inflate(R.layout.item_generated_card, containerItems, false);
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

            // Visual highlight if selected
            boolean isSelected = selectedItemIds.contains(item.getId());
            if (isSelected) {
                cardView.setCardBackgroundColor(Color.parseColor("#E8F5E9"));
            } else {
                cardView.setCardBackgroundColor(Color.WHITE);
            }

            cardView.setOnClickListener(v -> {
                if (selectedItemIds.contains(item.getId())) {
                    selectedItemIds.remove(item.getId());
                } else {
                    selectedItemIds.add(item.getId());
                }
                renderCards(containerItems);
            });

            containerItems.addView(cardView);
        }
    }
}
