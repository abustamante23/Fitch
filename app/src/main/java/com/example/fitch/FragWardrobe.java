package com.example.fitch;

import android.app.AlertDialog;
import android.graphics.Color;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ProgressBar;
import android.widget.SearchView;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.navigation.NavOptions;
import androidx.navigation.Navigation;
import androidx.recyclerview.widget.GridLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.google.android.material.chip.Chip;
import com.google.android.material.chip.ChipGroup;
import com.google.android.material.floatingactionbutton.FloatingActionButton;

import java.util.ArrayList;
import java.util.List;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragWardrobe extends Fragment {

    private RecyclerView recyclerView;
    private AdaptWardrobe adapter;
    private ProgressBar progressWardrobe;
    private TextView tvWardrobeEmptyOrError;

    // Initialize lists immediately to avoid null pointer exceptions
    private final List<ClothingItem> entireList = new ArrayList<>();
    private final List<ClothingItem> displayedList = new ArrayList<>();

    private String currentCategory = "ALL";
    private String currentSearch = "";
    private boolean isLoading = false;
    private boolean hasLoadError = false;
    private String lastErrorMessage = "";

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_wardrobe, container, false);

        recyclerView = view.findViewById(R.id.recyclerViewWardrobe);
        progressWardrobe = view.findViewById(R.id.progressWardrobe);
        tvWardrobeEmptyOrError = view.findViewById(R.id.tvWardrobeEmptyOrError);
        int spanCount = getResources().getConfiguration().orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
                ? 4
                : 2;
        recyclerView.setLayoutManager(new GridLayoutManager(getContext(), spanCount));

        adapter = new AdaptWardrobe(displayedList, new AdaptWardrobe.OnItemListener() {
            @Override
            public void onEditClick(ClothingItem item) {
                // Bundle existing item data to pass to FragAddItem for editing
                Bundle bundle = new Bundle();
                bundle.putInt("item_id", item.getId());
                bundle.putString("item_name", item.getItemName());
                bundle.putString("item_category", item.getCategory());
                bundle.putString("item_color", item.getPrimaryColor());
                bundle.putString("item_pattern", item.getPattern());
                bundle.putInt("item_formality", item.getFormality());
                bundle.putInt("item_warmth", item.getWarmth());
                bundle.putBoolean("item_waterproof", item.isWaterproof());
                bundle.putString("item_image_uri", item.getImageUri());

                if (ApiErrorHelper.isFragmentAlive(FragWardrobe.this) && getView() != null) {
                    Navigation.findNavController(getView()).navigate(R.id.navigation_add_item, bundle);
                }
            }

            @Override
            public void onDeleteClick(ClothingItem item) {
                // Show "Are you sure?" confirmation dialog
                new AlertDialog.Builder(requireContext())
                        .setTitle("Delete Item")
                        .setMessage("Are you sure you want to delete " + item.getItemName() + "?")
                        .setPositiveButton("Delete", (dialog, which) -> {
                            deleteItemFromBackend(item.getId());
                        })
                        .setNegativeButton("Cancel", null)
                        .show();
            }
        });
        recyclerView.setAdapter(adapter);

        FloatingActionButton addItem = view.findViewById(R.id.addItem);
        addItem.setOnClickListener(v -> {
            Navigation.findNavController(v).navigate(R.id.navigation_add_item);
        });

        Button btnLogout = view.findViewById(R.id.btnLogout);
        btnLogout.setOnClickListener(v -> {
            AuthManager.clearToken(getContext());
            NavOptions navOptions = new NavOptions.Builder()
                    .setPopUpTo(R.id.nav_graph, true)
                    .build();
            Navigation.findNavController(v).navigate(R.id.navigation_login, null, navOptions);
        });

        // Fetch data from backend on startup
        fetchWardrobeItemsFromBackend();

        // Listen for when an item is successfully added, then re-fetch from backend
        getParentFragmentManager().setFragmentResultListener("addItemRequestKey", getViewLifecycleOwner(), (requestKey, bundle) -> {
            fetchWardrobeItemsFromBackend();
        });

        SearchView searchView = view.findViewById(R.id.searchView);
        searchView.setOnQueryTextListener(new SearchView.OnQueryTextListener() {
            @Override
            public boolean onQueryTextSubmit(String query) {
                currentSearch = query;
                filterClothes();
                return true;
            }

            @Override
            public boolean onQueryTextChange(String newText) {
                currentSearch = newText;
                filterClothes();
                return true;
            }
        });

        ChipGroup chipGroup = view.findViewById(R.id.chipGroupCategories);
        chipGroup.setOnCheckedChangeListener((group, checkedId) -> {
            Chip chip = group.findViewById(checkedId);
            if (chip != null) {
                currentCategory = chip.getText().toString();
            } else {
                currentCategory = "ALL";
            }
            filterClothes();
        });

        return view;
    }

    @Override
    public void onResume() {
        super.onResume();
        fetchWardrobeItemsFromBackend();
    }

    private void setLoadingState(boolean loading) {
        isLoading = loading;
        ApiErrorHelper.runOnMainIfAlive(this, () -> {
            if (progressWardrobe != null) {
                progressWardrobe.setVisibility(loading ? View.VISIBLE : View.GONE);
            }
            if (loading && tvWardrobeEmptyOrError != null) {
                tvWardrobeEmptyOrError.setVisibility(View.GONE);
            }
            updateWardrobeVisibility();
        });
    }

    private void updateWardrobeVisibility() {
        if (recyclerView == null || tvWardrobeEmptyOrError == null) return;

        if (isLoading) {
            recyclerView.setVisibility(View.INVISIBLE);
            tvWardrobeEmptyOrError.setVisibility(View.GONE);
            return;
        }

        if (hasLoadError && entireList.isEmpty()) {
            recyclerView.setVisibility(View.INVISIBLE);
            tvWardrobeEmptyOrError.setTextColor(Color.parseColor("#B00020"));
            tvWardrobeEmptyOrError.setText(lastErrorMessage.isEmpty() ? "Failed to load wardrobe." : lastErrorMessage);
            tvWardrobeEmptyOrError.setVisibility(View.VISIBLE);
            return;
        }

        if (displayedList.isEmpty()) {
            recyclerView.setVisibility(View.INVISIBLE);
            tvWardrobeEmptyOrError.setTextColor(Color.parseColor("#666666"));
            if (entireList.isEmpty()) {
                tvWardrobeEmptyOrError.setText("Your wardrobe is empty. Tap + to add your first clothing item.");
            } else {
                tvWardrobeEmptyOrError.setText("No clothing items match your current filter.");
            }
            tvWardrobeEmptyOrError.setVisibility(View.VISIBLE);
        } else {
            tvWardrobeEmptyOrError.setVisibility(View.GONE);
            recyclerView.setVisibility(View.VISIBLE);
        }
    }

    private void fetchWardrobeItemsFromBackend() {
        setLoadingState(true);
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(@NonNull Call<List<ClothingItem>> call, @NonNull Response<List<ClothingItem>> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragWardrobe.this, response)) {
                    setLoadingState(false);
                    return;
                }
                if (response.isSuccessful() && response.body() != null) {
                    ApiErrorHelper.runOnMainIfAlive(FragWardrobe.this, () -> {
                        hasLoadError = false;
                        lastErrorMessage = "";
                        entireList.clear();
                        entireList.addAll(response.body());
                        setLoadingState(false);
                        filterClothes();
                    });
                    } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Failed to load wardrobe");
                    ApiErrorHelper.runOnMainIfAlive(FragWardrobe.this, () -> {
                        hasLoadError = true;
                        lastErrorMessage = errorMsg;
                        setLoadingState(false);
                        ApiErrorHelper.showToastSafe(FragWardrobe.this, errorMsg);
                    });
                }
            }

            @Override
            public void onFailure(@NonNull Call<List<ClothingItem>> call, @NonNull Throwable t) {
                String netMsg = ApiErrorHelper.getNetworkErrorMessage(t);
                ApiErrorHelper.runOnMainIfAlive(FragWardrobe.this, () -> {
                    hasLoadError = true;
                    lastErrorMessage = netMsg;
                    setLoadingState(false);
                    ApiErrorHelper.showToastSafe(FragWardrobe.this, netMsg);
                });
            }
        });
    }

    private void deleteItemFromBackend(int itemId) {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.deleteItem(itemId).enqueue(new Callback<Void>() {
            @Override
            public void onResponse(Call<Void> call, Response<Void> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragWardrobe.this, response)) {
                    return;
                }
                if (response.isSuccessful()) {
                    ApiErrorHelper.showToastSafe(FragWardrobe.this, "Item deleted");
                    fetchWardrobeItemsFromBackend(); // Refresh list
                } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Failed to delete item");
                    ApiErrorHelper.showToastSafe(FragWardrobe.this, errorMsg);
                }
            }

            @Override
            public void onFailure(Call<Void> call, Throwable t) {
                ApiErrorHelper.showToastSafe(FragWardrobe.this, ApiErrorHelper.getNetworkErrorMessage(t));
            }
        });
    }

    private void filterClothes() {
        displayedList.clear();
        String queryLower = currentSearch != null ? currentSearch.toLowerCase() : "";

        for (ClothingItem item : entireList) {
            String cat = item.getCategory() != null ? item.getCategory() : "";
            String itemName = item.getItemName() != null ? item.getItemName() : "";

            boolean matchCategory = currentCategory.equalsIgnoreCase("ALL") || cat.equalsIgnoreCase(currentCategory);
            boolean matchSearch = itemName.toLowerCase().contains(queryLower) || cat.toLowerCase().contains(queryLower);

            if (matchCategory && matchSearch) {
                displayedList.add(item);
            }
        }
        adapter.notifyDataSetChanged();
        updateWardrobeVisibility();
    }
}
