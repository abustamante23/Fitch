package com.example.fitch;

import android.app.AlertDialog;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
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

import androidx.activity.OnBackPressedCallback;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.cardview.widget.CardView;
import androidx.fragment.app.Fragment;
import androidx.navigation.NavOptions;
import androidx.navigation.Navigation;

import java.io.Serializable;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragGenerate extends Fragment {

    private static final String[] SLOT_CATEGORIES = {"TOP", "BOTTOM", "SHOES"};

    private CheckBox cbTop, cbBottom, cbShoes, cbOuterwear;
    private TextView tvAvailableItems;
    private TextView tvGenerateStatus;
    private Button btnGenerateOutfit;

    private boolean isGenerating = false;
    private boolean isSavingOutfit = false;
    private boolean isResultShowing = false;
    private final List<OutfitRecommendation> recommendations = new ArrayList<>();
    private final List<ClothingItem> allCleanItems = new ArrayList<>();
    private final Map<Integer, ClothingItem> itemMap = new HashMap<>();
    private int currentIndex = 0;
    private final Set<Integer> selectedItemIds = new HashSet<>();
    private int requestToken = 0;

    private OnBackPressedCallback onBackPressedCallback;
    private Runnable hideResultViewRunnable;

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        FrameLayout rootContainer = new FrameLayout(requireContext());
        rootContainer.setLayoutParams(new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));

        View inputView = inflater.inflate(R.layout.frag_generate, rootContainer, false);
        rootContainer.addView(inputView);

        cbTop = inputView.findViewById(R.id.cbTop);
        cbBottom = inputView.findViewById(R.id.cbBottom);
        cbShoes = inputView.findViewById(R.id.cbShoes);
        cbOuterwear = inputView.findViewById(R.id.cbOuterwear);
        tvAvailableItems = inputView.findViewById(R.id.tvAvailableItems);
        tvGenerateStatus = inputView.findViewById(R.id.tvGenerateStatus);
        btnGenerateOutfit = inputView.findViewById(R.id.btnGenerateOutfit);

        btnGenerateOutfit.setOnClickListener(v -> requestScoredOutfits(rootContainer, inputView));

        if (savedInstanceState != null) {
            isResultShowing = savedInstanceState.getBoolean("is_result_showing", false);
            currentIndex = savedInstanceState.getInt("current_index", 0);
            ArrayList<Integer> savedSelected = savedInstanceState.getIntegerArrayList("selected_item_ids");
            if (savedSelected != null) {
                selectedItemIds.clear();
                selectedItemIds.addAll(savedSelected);
            }
            if (cbTop != null) cbTop.setChecked(savedInstanceState.getBoolean("cb_top", true));
            if (cbBottom != null) cbBottom.setChecked(savedInstanceState.getBoolean("cb_bottom", true));
            if (cbShoes != null) cbShoes.setChecked(savedInstanceState.getBoolean("cb_shoes", true));

            // Restore scored recommendations so rotation does not trigger a duplicate API call
            Object savedRecs = savedInstanceState.getSerializable("recommendations");
            if (savedRecs instanceof List) {
                List<?> recsList = (List<?>) savedRecs;
                boolean allOutfitRecs = true;
                for (Object o : recsList) {
                    if (!(o instanceof OutfitRecommendation)) {
                        allOutfitRecs = false;
                        break;
                    }
                }
                if (allOutfitRecs) {
                    recommendations.clear();
                    for (Object o : recsList) {
                        recommendations.add((OutfitRecommendation) o);
                    }
                }
            }
            Object savedClean = savedInstanceState.getSerializable("all_clean_items");
            if (savedClean instanceof List) {
                List<?> cleanList = (List<?>) savedClean;
                boolean allClothingItems = true;
                for (Object o : cleanList) {
                    if (!(o instanceof ClothingItem)) {
                        allClothingItems = false;
                        break;
                    }
                }
                if (allClothingItems) {
                    allCleanItems.clear();
                    for (Object o : cleanList) {
                        allCleanItems.add((ClothingItem) o);
                    }
                }
            }
            Object savedMap = savedInstanceState.getSerializable("item_map");
            if (savedMap instanceof Map) {
                Map<?, ?> rawMap = (Map<?, ?>) savedMap;
                boolean allIntClothingItem = true;
                for (Map.Entry<?, ?> entry : rawMap.entrySet()) {
                    if (!(entry.getKey() instanceof Integer) || !(entry.getValue() instanceof ClothingItem)) {
                        allIntClothingItem = false;
                        break;
                    }
                }
                if (allIntClothingItem) {
                    @SuppressWarnings("unchecked")
                    Map<Integer, ClothingItem> typedMap = (Map<Integer, ClothingItem>) rawMap;
                    itemMap.clear();
                    itemMap.putAll(typedMap);
                }
            }
        }

        // Re-inflate the generated outfit view after rotation if one was showing
        if (isResultShowing && !recommendations.isEmpty() && currentIndex >= 0
                && currentIndex < recommendations.size()) {
            showGeneratedOutfitView(rootContainer, inputView);
        }

        return rootContainer;
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        super.onViewCreated(view, savedInstanceState);
        onBackPressedCallback = new OnBackPressedCallback(isResultShowing) {
            @Override
            public void handleOnBackPressed() {
                if (isResultShowing && hideResultViewRunnable != null) {
                    hideResultViewRunnable.run();
                }
            }
        };
        requireActivity().getOnBackPressedDispatcher().addCallback(getViewLifecycleOwner(), onBackPressedCallback);
    }

    @Override
    public void onSaveInstanceState(@NonNull Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean("is_result_showing", isResultShowing);
        outState.putInt("current_index", currentIndex);
        outState.putIntegerArrayList("selected_item_ids", new ArrayList<>(selectedItemIds));
        if (cbTop != null) outState.putBoolean("cb_top", cbTop.isChecked());
        if (cbBottom != null) outState.putBoolean("cb_bottom", cbBottom.isChecked());
        if (cbShoes != null) outState.putBoolean("cb_shoes", cbShoes.isChecked());
        if (!recommendations.isEmpty()) {
            outState.putSerializable("recommendations", new ArrayList<>(recommendations));
        }
        if (!allCleanItems.isEmpty()) {
            outState.putSerializable("all_clean_items", new ArrayList<>(allCleanItems));
        }
        if (!itemMap.isEmpty()) {
            outState.putSerializable("item_map", new HashMap<>(itemMap));
        }
    }

    @Override
    public void onResume() {
        super.onResume();
        if (!isResultShowing) {
            recommendations.clear();
            allCleanItems.clear();
            itemMap.clear();
            currentIndex = 0;
            selectedItemIds.clear();
        }
        fetchCleanItemSummary();
    }

    private Set<String> getCheckedCategories() {
        Set<String> checked = new HashSet<>();
        if (cbTop != null && cbTop.isChecked()) checked.add("TOP");
        if (cbBottom != null && cbBottom.isChecked()) checked.add("BOTTOM");
        if (cbShoes != null && cbShoes.isChecked()) checked.add("SHOES");
        return checked;
    }

    private void fetchCleanItemSummary() {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(@NonNull Call<List<ClothingItem>> call, @NonNull Response<List<ClothingItem>> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragGenerate.this, response)) {
                    return;
                }
                if (!isAdded()) return;
                if (response.isSuccessful() && response.body() != null) {
                    allCleanItems.clear();
                    itemMap.clear();
                    for (ClothingItem item : response.body()) {
                        itemMap.put(item.getId(), item);
                        if ("CLEAN".equalsIgnoreCase(item.getStatus())) {
                            allCleanItems.add(item);
                        }
                    }
                    if (tvAvailableItems != null) {
                        tvAvailableItems.setText(allCleanItems.size() + " clean items available");
                    }
                } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Failed to load clean items");
                    ApiErrorHelper.showToastSafe(FragGenerate.this, errorMsg);
                }
            }

            @Override
            public void onFailure(@NonNull Call<List<ClothingItem>> call, @NonNull Throwable t) {
                ApiErrorHelper.showToastSafe(FragGenerate.this, ApiErrorHelper.getNetworkErrorMessage(t));
                if (isAdded() && tvAvailableItems != null) {
                    tvAvailableItems.setText("Clean items available");
                }
            }
        });
    }

    private void requestScoredOutfits(FrameLayout rootContainer, View inputView) {
        Set<String> checkedCategories = getCheckedCategories();
        if (checkedCategories.isEmpty()) {
            showStatus("Select at least one of Tops, Bottoms, or Shoes.");
            return;
        }

        if (isGenerating) return;
        final int currentToken = ++requestToken;
        isGenerating = true;
        btnGenerateOutfit.setEnabled(false);
        btnGenerateOutfit.setText("Generating...");
        hideStatus();

        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

        // Fetch all items first to map IDs to details
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(@NonNull Call<List<ClothingItem>> call, @NonNull Response<List<ClothingItem>> response) {
                if (!isAdded() || currentToken != requestToken) return;
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragGenerate.this, response)) {
                    isGenerating = false;
                    btnGenerateOutfit.setEnabled(true);
                    btnGenerateOutfit.setText("Generate Outfit");
                    return;
                }
                if (response.isSuccessful() && response.body() != null) {
                    allCleanItems.clear();
                    itemMap.clear();
                    for (ClothingItem item : response.body()) {
                        itemMap.put(item.getId(), item);
                        if ("CLEAN".equalsIgnoreCase(item.getStatus())) {
                            allCleanItems.add(item);
                        }
                    }
                }
                executeOutfitRequest(currentToken, apiService, rootContainer, inputView);
            }

            @Override
            public void onFailure(@NonNull Call<List<ClothingItem>> call, @NonNull Throwable t) {
                if (!isAdded() || currentToken != requestToken) return;
                executeOutfitRequest(currentToken, apiService, rootContainer, inputView);
            }
        });
    }

    private void executeOutfitRequest(int currentToken, ApiService apiService, FrameLayout rootContainer, View inputView) {
        apiService.getOutfitRecommendations().enqueue(new Callback<List<OutfitRecommendation>>() {
            @Override
            public void onResponse(@NonNull Call<List<OutfitRecommendation>> call,
                                   @NonNull Response<List<OutfitRecommendation>> response) {
                if (!isAdded() || currentToken != requestToken) return;
                isGenerating = false;

                View currentRoot = getView();
                Button activeBtn = currentRoot != null ? currentRoot.findViewById(R.id.btnGenerateOutfit) : btnGenerateOutfit;
                if (activeBtn != null) {
                    activeBtn.setEnabled(true);
                    activeBtn.setText("Generate Outfit");
                }

                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragGenerate.this, response)) {
                    return;
                }

                if (response.isSuccessful() && response.body() != null) {
                    recommendations.clear();
                    recommendations.addAll(response.body());
                    currentIndex = 0;
                    selectedItemIds.clear();

                    if (recommendations.isEmpty()) {
                        showMissingCategoryExplanation();
                        return;
                    }

                    // Populate item details for each recommendation
                    for (OutfitRecommendation rec : recommendations) {
                        ensureRecommendationItems(rec);
                    }

                    if (currentRoot instanceof FrameLayout) {
                        View existingInput = currentRoot.findViewById(R.id.fragGenerateInputRoot);
                        if (existingInput != null) {
                            showGeneratedOutfitView((FrameLayout) currentRoot, existingInput);
                        }
                    }
                } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Couldn't generate outfits");
                    ApiErrorHelper.showToastSafe(FragGenerate.this, errorMsg);
                }
            }

            @Override
            public void onFailure(@NonNull Call<List<OutfitRecommendation>> call, @NonNull Throwable t) {
                if (!isAdded() || currentToken != requestToken) return;
                isGenerating = false;

                View currentRoot = getView();
                Button activeBtn = currentRoot != null ? currentRoot.findViewById(R.id.btnGenerateOutfit) : btnGenerateOutfit;
                if (activeBtn != null) {
                    activeBtn.setEnabled(true);
                    activeBtn.setText("Generate Outfit");
                }
                ApiErrorHelper.showToastSafe(FragGenerate.this, ApiErrorHelper.getNetworkErrorMessage(t));
            }
        });
    }

    private void ensureRecommendationItems(OutfitRecommendation rec) {
        if (rec == null) return;

        List<ScoredOutfitItem> builtItems = new ArrayList<>();
        List<Integer> ids = rec.getItemIds();
        if (ids == null || ids.isEmpty()) {
            ids = new ArrayList<>();
            if (rec.getTopId() != null) ids.add(rec.getTopId());
            if (rec.getBottomId() != null) ids.add(rec.getBottomId());
            if (rec.getShoesId() != null) ids.add(rec.getShoesId());
        }

        List<ScoredOutfitItem> existingItems = rec.getItems();

        for (int i = 0; i < ids.size(); i++) {
            int id = ids.get(i);
            ClothingItem cleanItem = itemMap.get(id);

            ScoredOutfitItem scored = new ScoredOutfitItem();
            scored.setId(id);

            if (cleanItem != null) {
                scored.setName(cleanItem.getItemName());
                scored.setCategory(cleanItem.getCategory());
                scored.setPrimaryColor(cleanItem.getPrimaryColor());
                scored.setImageUri(cleanItem.getImageUri());
            } else if (existingItems != null && i < existingItems.size() && existingItems.get(i) != null) {
                ScoredOutfitItem exist = existingItems.get(i);
                scored.setName(exist.getName());
                scored.setCategory(exist.getCategory());
                scored.setPrimaryColor(exist.getPrimaryColor());
                scored.setColorHex(exist.getColorHex());
                scored.setImageUri(exist.getImageUri());
            } else {
                String fallbackName = "Item #" + id;
                if (i == 0 && rec.getTop() != null) fallbackName = rec.getTop();
                else if (i == 1 && rec.getBottom() != null) fallbackName = rec.getBottom();
                else if (i == 2 && rec.getShoes() != null) fallbackName = rec.getShoes();

                String fallbackCat = i < SLOT_CATEGORIES.length ? SLOT_CATEGORIES[i] : "";
                scored.setName(fallbackName);
                scored.setCategory(fallbackCat);
            }
            builtItems.add(scored);
        }

        rec.setItems(builtItems);
    }

    private void showMissingCategoryExplanation() {
        boolean hasTop = false, hasBottom = false, hasShoes = false;

        for (ClothingItem item : allCleanItems) {
            String cat = item.getCategory() != null ? item.getCategory().trim().toUpperCase() : "";
            if ("TOP".equals(cat)) hasTop = true;
            else if ("BOTTOM".equals(cat)) hasBottom = true;
            else if ("SHOES".equals(cat)) hasShoes = true;
        }

        List<String> missing = new ArrayList<>();
        if (!hasTop) missing.add("clean top");
        if (!hasBottom) missing.add("clean bottom");
        if (!hasShoes) missing.add("clean pair of shoes");

        if (missing.isEmpty()) {
            showStatus("No outfit combinations could be scored right now.");
        } else {
            showStatus("Add at least one " + String.join(", ", missing) + " to generate an outfit.");
        }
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

        isResultShowing = true;
        if (onBackPressedCallback != null) {
            onBackPressedCallback.setEnabled(true);
        }

        hideResultViewRunnable = () -> {
            isResultShowing = false;
            if (onBackPressedCallback != null) {
                onBackPressedCallback.setEnabled(false);
            }
            selectedItemIds.clear();
            rootContainer.removeView(resultView);
            inputView.setVisibility(View.VISIBLE);
        };

        btnBack.setOnClickListener(v -> {
            if (hideResultViewRunnable != null) {
                hideResultViewRunnable.run();
            }
        });

        renderCurrentRecommendation(containerItems);

        // Regenerate All
        btnRegenerateAll.setOnClickListener(v -> {
            if (recommendations.isEmpty()) return;

            if (recommendations.size() > 1) {
                currentIndex = (currentIndex + 1) % recommendations.size();
                selectedItemIds.clear();
                renderCurrentRecommendation(containerItems);
                ApiErrorHelper.showToastSafe(FragGenerate.this, "Switched to next outfit combination");
            } else {
                ApiErrorHelper.showToastSafe(FragGenerate.this, "Only one scored outfit available");
            }
        });

        // Regenerate Selected
        btnRegenerateSelected.setOnClickListener(v -> {
            if (selectedItemIds.isEmpty()) {
                ApiErrorHelper.showToastSafe(FragGenerate.this, "Tap one or more items to select them first");
                return;
            }

            OutfitRecommendation currentRec = recommendations.get(currentIndex);
            List<ScoredOutfitItem> currentItems = currentRec.getItems();
            if (currentItems == null || currentItems.isEmpty()) return;

            // Scan forward for a scored recommendation that keeps unselected items unchanged
            int matchIndex = findMatchingRecommendationIndex(currentItems, selectedItemIds, currentIndex);
            if (matchIndex != -1) {
                currentIndex = matchIndex;
                selectedItemIds.clear();
                renderCurrentRecommendation(containerItems);
                ApiErrorHelper.showToastSafe(FragGenerate.this, "Swapped selected items");
            } else {
                ApiErrorHelper.showToastSafe(FragGenerate.this, "No other scored match with those items kept");
            }
        });

        // Save Outfit
        btnSaveOutfit.setOnClickListener(v -> {
            if (recommendations.isEmpty() || currentIndex >= recommendations.size()) return;
            OutfitRecommendation current = recommendations.get(currentIndex);
            List<Integer> filteredIds = getFilteredItemIdsForSave(current);
            if (filteredIds.isEmpty()) {
                ApiErrorHelper.showToastSafe(FragGenerate.this, "No items to save for selected categories");
                return;
            }

            EditText input = new EditText(requireContext());
            input.setText("My Outfit");
            input.setSelection(input.getText().length());

            new AlertDialog.Builder(requireContext())
                    .setTitle("Save Outfit")
                    .setMessage("Enter outfit name:")
                    .setView(input)
                    .setPositiveButton("Save", (dialog, which) -> {
                        if (isSavingOutfit) return;
                        isSavingOutfit = true;
                        btnSaveOutfit.setEnabled(false);
                        btnSaveOutfit.setText("Saving...");

                        String rawName = input.getText().toString().trim();
                        String outfitName = rawName.isEmpty() ? "My Outfit" : rawName;

                        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
                        apiService.createOutfit(new OutfitCreate(outfitName, filteredIds))
                                .enqueue(new Callback<OutfitRead>() {
                                    @Override
                                    public void onResponse(@NonNull Call<OutfitRead> call, @NonNull Response<OutfitRead> response) {
                                        if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragGenerate.this, response)) {
                                            ApiErrorHelper.runOnMainIfAlive(FragGenerate.this, () -> {
                                                btnSaveOutfit.setEnabled(true);
                                                btnSaveOutfit.setText("Save Outfit");
                                                isSavingOutfit = false;
                                            });
                                            return;
                                        }
                                        if (!isAdded()) {
                                            isSavingOutfit = false;
                                            return;
                                        }
                                        if (response.isSuccessful()) {
                                            ApiErrorHelper.runOnMainIfAlive(FragGenerate.this, () -> {
                                                btnSaveOutfit.setEnabled(true);
                                                btnSaveOutfit.setText("Save Outfit");
                                                isSavingOutfit = false;
                                                ApiErrorHelper.showToastSafe(FragGenerate.this, "Outfit saved successfully!");
                                                isResultShowing = false;
                                                selectedItemIds.clear();
                                                rootContainer.removeView(resultView);
                                                inputView.setVisibility(View.VISIBLE);
                                            });
                                        } else {
                                            String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Failed to save outfit");
                                            ApiErrorHelper.runOnMainIfAlive(FragGenerate.this, () -> {
                                                btnSaveOutfit.setEnabled(true);
                                                btnSaveOutfit.setText("Save Outfit");
                                                isSavingOutfit = false;
                                                ApiErrorHelper.showToastSafe(FragGenerate.this, errorMsg);
                                            });
                                        }
                                    }

                                    @Override
                                    public void onFailure(@NonNull Call<OutfitRead> call, @NonNull Throwable t) {
                                        isSavingOutfit = false;
                                        ApiErrorHelper.runOnMainIfAlive(FragGenerate.this, () -> {
                                            btnSaveOutfit.setEnabled(true);
                                            btnSaveOutfit.setText("Save Outfit");
                                            ApiErrorHelper.showToastSafe(FragGenerate.this, ApiErrorHelper.getNetworkErrorMessage(t));
                                        });
                                    }
                                });
                    })
                    .setNegativeButton("Cancel", null)
                    .show();
        });
    }

    private boolean regenerateRandomFromCleanWardrobe(@Nullable Set<Integer> targetItemIds) {
        if (allCleanItems.isEmpty() || recommendations.isEmpty() || currentIndex >= recommendations.size()) {
            return false;
        }

        OutfitRecommendation rec = recommendations.get(currentIndex);
        List<ScoredOutfitItem> items = rec.getItems();
        if (items == null) return false;

        boolean swappedAny = false;

        for (int i = 0; i < items.size(); i++) {
            ScoredOutfitItem item = items.get(i);
            if (item == null) continue;

            if (targetItemIds != null && !targetItemIds.contains(item.getId())) {
                continue;
            }

            String category = i < SLOT_CATEGORIES.length ? SLOT_CATEGORIES[i] : item.getCategory();

            List<ClothingItem> candidates = new ArrayList<>();
            for (ClothingItem cleanItem : allCleanItems) {
                if (cleanItem.getCategory() != null && cleanItem.getCategory().equalsIgnoreCase(category)) {
                    if (cleanItem.getId() != item.getId()) {
                        candidates.add(cleanItem);
                    }
                }
            }

            if (!candidates.isEmpty()) {
                Collections.shuffle(candidates);
                ClothingItem replacement = candidates.get(0);

                item.setId(replacement.getId());
                item.setName(replacement.getItemName());
                item.setCategory(replacement.getCategory());
                item.setPrimaryColor(replacement.getPrimaryColor());
                item.setImageUri(replacement.getImageUri());

                swappedAny = true;
            }
        }

        return swappedAny;
    }

    private int findMatchingRecommendationIndex(List<ScoredOutfitItem> currentItems,
                                                Set<Integer> toRegenerateIds,
                                                int startIndex) {
        int total = recommendations.size();
        for (int step = 1; step < total; step++) {
            int candidateIdx = (startIndex + step) % total;
            List<ScoredOutfitItem> candidateItems = recommendations.get(candidateIdx).getItems();
            if (candidateItems == null || candidateItems.size() != currentItems.size()) {
                continue;
            }

            boolean allUnselectedMatch = true;
            boolean atLeastOneSelectedChanged = false;

            for (int i = 0; i < currentItems.size(); i++) {
                int currId = currentItems.get(i).getId();
                int candId = candidateItems.get(i).getId();

                if (toRegenerateIds.contains(currId)) {
                    if (candId != currId) {
                        atLeastOneSelectedChanged = true;
                    }
                } else {
                    if (candId != currId) {
                        allUnselectedMatch = false;
                        break;
                    }
                }
            }

            if (allUnselectedMatch && atLeastOneSelectedChanged) {
                return candidateIdx;
            }
        }
        return -1;
    }

    private List<Integer> getFilteredItemIdsForSave(OutfitRecommendation rec) {
        Set<String> checked = getCheckedCategories();
        List<Integer> result = new ArrayList<>();
        List<ScoredOutfitItem> items = rec.getItems();

        if (items != null && !items.isEmpty()) {
            for (int i = 0; i < items.size(); i++) {
                String slot = i < SLOT_CATEGORIES.length ? SLOT_CATEGORIES[i] : "";
                if (checked.contains(slot)) {
                    result.add(items.get(i).getId());
                }
            }
            return result;
        }

        if (rec.getItemIds() != null) {
            List<Integer> rawIds = rec.getItemIds();
            for (int i = 0; i < rawIds.size(); i++) {
                String slot = i < SLOT_CATEGORIES.length ? SLOT_CATEGORIES[i] : "";
                if (checked.contains(slot)) {
                    result.add(rawIds.get(i));
                }
            }
        }
        return result;
    }

    private void renderCurrentRecommendation(LinearLayout containerItems) {
        containerItems.removeAllViews();
        if (recommendations.isEmpty() || currentIndex < 0 || currentIndex >= recommendations.size()) return;

        OutfitRecommendation rec = recommendations.get(currentIndex);
        List<ScoredOutfitItem> items = rec.getItems();

        if (items != null && !items.isEmpty()) {
            for (int i = 0; i < items.size(); i++) {
                ScoredOutfitItem item = items.get(i);
                if (item == null) continue;

                String slot = i < SLOT_CATEGORIES.length ? SLOT_CATEGORIES[i] : "";
                String normalizedCat = item.getCategory() != null ? item.getCategory().trim().toUpperCase() : "";
                String effectiveSlot = !slot.isEmpty() ? slot : normalizedCat;

                Set<String> checked = getCheckedCategories();
                if (!effectiveSlot.isEmpty() && !checked.contains(effectiveSlot)) {
                    continue;
                }

                CardView cardView = (CardView) LayoutInflater.from(getContext())
                        .inflate(R.layout.item_generated_card, containerItems, false);

                TextView tvName = cardView.findViewById(R.id.tvItemName);
                TextView tvCat = cardView.findViewById(R.id.tvItemCategory);
                ImageView imgIcon = cardView.findViewById(R.id.imgItemIcon);
                View swatchColor = cardView.findViewById(R.id.swatchColor);
                TextView tvItemColor = cardView.findViewById(R.id.tvItemColor);
                TextView tvSelectedBadge = cardView.findViewById(R.id.tvSelectedBadge);

                String displayName = (item.getName() != null && !item.getName().isEmpty())
                        ? item.getName()
                        : "Item #" + item.getId();
                tvName.setText(displayName);
                tvCat.setText(effectiveSlot);

                // Load image using authenticated ImageLoader
                if (item.getImageUri() != null && !item.getImageUri().isEmpty()) {
                    ImageLoader.loadImage(getContext(), item.getImageUri(), imgIcon, R.mipmap.camera_icon);
                } else {
                    imgIcon.setImageResource(R.mipmap.camera_icon);
                }

                if (item.getColorHex() != null && !item.getColorHex().trim().isEmpty()) {
                    try {
                        int parsedColor = Color.parseColor(item.getColorHex().trim());
                        if (swatchColor != null) {
                            swatchColor.setVisibility(View.VISIBLE);
                            GradientDrawable bg = new GradientDrawable();
                            bg.setShape(GradientDrawable.OVAL);
                            bg.setColor(parsedColor);
                            bg.setStroke(2, Color.parseColor("#CCCCCC"));
                            swatchColor.setBackground(bg);
                        }
                    } catch (IllegalArgumentException ignored) {
                        showColorText(tvItemColor, item.getPrimaryColor());
                    }
                } else {
                    showColorText(tvItemColor, item.getPrimaryColor());
                }

                cardView.setTag(item.getId());

                boolean isSelected = selectedItemIds.contains(item.getId());
                if (isSelected) {
                    cardView.setCardBackgroundColor(Color.parseColor("#E8F5E9"));
                    if (tvSelectedBadge != null) tvSelectedBadge.setVisibility(View.VISIBLE);
                } else {
                    cardView.setCardBackgroundColor(Color.WHITE);
                    if (tvSelectedBadge != null) tvSelectedBadge.setVisibility(View.GONE);
                }

                final int itemId = item.getId();
                cardView.setOnClickListener(v -> {
                    if (selectedItemIds.contains(itemId)) {
                        selectedItemIds.remove(itemId);
                    } else {
                        selectedItemIds.add(itemId);
                    }
                    updateCardSelectionStates(containerItems);
                });

                containerItems.addView(cardView);
            }
        }
    }

    private void updateCardSelectionStates(LinearLayout containerItems) {
        if (containerItems == null) return;
        for (int i = 0; i < containerItems.getChildCount(); i++) {
            View child = containerItems.getChildAt(i);
            if (child instanceof CardView) {
                CardView cardView = (CardView) child;
                Object tag = cardView.getTag();
                if (tag instanceof Integer) {
                    int itemId = (Integer) tag;
                    boolean isSelected = selectedItemIds.contains(itemId);
                    cardView.setCardBackgroundColor(isSelected ? Color.parseColor("#E8F5E9") : Color.WHITE);

                    TextView tvSelectedBadge = cardView.findViewById(R.id.tvSelectedBadge);
                    if (tvSelectedBadge != null) {
                        tvSelectedBadge.setVisibility(isSelected ? View.VISIBLE : View.GONE);
                    }
                }
            }
        }
    }

    private void showColorText(TextView tvItemColor, String primaryColor) {
        if (tvItemColor != null && primaryColor != null && !primaryColor.trim().isEmpty()) {
            tvItemColor.setVisibility(View.VISIBLE);
            tvItemColor.setText(primaryColor);
        }
    }

    private void showStatus(String message) {
        if (tvGenerateStatus != null) {
            tvGenerateStatus.setText(message);
            tvGenerateStatus.setVisibility(View.VISIBLE);
        }
    }

    private void hideStatus() {
        if (tvGenerateStatus != null) {
            tvGenerateStatus.setVisibility(View.GONE);
        }
    }

    private void handleUnauthorized() {
        AuthManager.clearToken(getContext());
        if (ApiErrorHelper.isFragmentAlive(FragGenerate.this) && getView() != null) {
            NavOptions navOptions = new NavOptions.Builder()
                    .setPopUpTo(R.id.nav_graph, true)
                    .build();
            Navigation.findNavController(getView()).navigate(R.id.navigation_login, null, navOptions);
        }
    }
}
