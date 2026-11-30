package com.example.fitch;

import android.app.AlertDialog;
import android.graphics.Color;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ProgressBar;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.navigation.NavOptions;
import androidx.navigation.Navigation;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragOutfits extends Fragment {

    private RecyclerView recyclerView;
    private AdaptOutfits adapter;
    private ProgressBar progressOutfits;
    private TextView tvOutfitsEmptyOrError;

    private final List<OutfitRead> outfitList = new ArrayList<>();
    private final Map<Integer, ClothingItem> itemMap = new HashMap<>();

    private boolean isLoading = false;
    private boolean hasLoadError = false;
    private String lastErrorMessage = "";

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_outfits, container, false);

        recyclerView = view.findViewById(R.id.recyclerViewOutfits);
        progressOutfits = view.findViewById(R.id.progressOutfits);
        tvOutfitsEmptyOrError = view.findViewById(R.id.tvOutfitsEmptyOrError);
        recyclerView.setLayoutManager(new LinearLayoutManager(getContext()));

        adapter = new AdaptOutfits(outfitList, itemMap, new AdaptOutfits.OnOutfitListener() {
            @Override
            public void onOutfitClick(OutfitRead outfit) {
                Bundle bundle = new Bundle();
                bundle.putInt("outfit_id", outfit.getId());
                bundle.putString("outfit_name", outfit.getOutfitName());
                bundle.putString("created_at", outfit.getCreatedAt());
                if (outfit.getItemIds() != null) {
                    bundle.putIntegerArrayList("item_ids", new ArrayList<>(outfit.getItemIds()));
                }
                if (view != null) {
                    Navigation.findNavController(view).navigate(R.id.fragOutfitDetail, bundle);
                }
            }

            @Override
            public void onDeleteClick(OutfitRead outfit) {
                new AlertDialog.Builder(requireContext())
                        .setTitle("Delete Outfit")
                        .setMessage("Are you sure you want to delete " + outfit.getOutfitName() + "?")
                        .setPositiveButton("Delete", (dialog, which) -> deleteOutfitFromBackend(outfit.getId()))
                        .setNegativeButton("Cancel", null)
                        .show();
            }
        });
        recyclerView.setAdapter(adapter);

        fetchData();

        return view;
    }

    @Override
    public void onResume() {
        super.onResume();
        fetchData();
    }

    private void setLoadingState(boolean loading) {
        isLoading = loading;
        ApiErrorHelper.runOnMainIfAlive(this, () -> {
            if (progressOutfits != null) {
                progressOutfits.setVisibility(loading ? View.VISIBLE : View.GONE);
            }
            if (loading && tvOutfitsEmptyOrError != null) {
                tvOutfitsEmptyOrError.setVisibility(View.GONE);
            }
            updateOutfitsVisibility();
        });
    }

    private void updateOutfitsVisibility() {
        if (recyclerView == null || tvOutfitsEmptyOrError == null) return;

        if (isLoading) {
            recyclerView.setVisibility(View.INVISIBLE);
            tvOutfitsEmptyOrError.setVisibility(View.GONE);
            return;
        }

        if (hasLoadError && outfitList.isEmpty()) {
            recyclerView.setVisibility(View.INVISIBLE);
            tvOutfitsEmptyOrError.setTextColor(Color.parseColor("#B00020"));
            tvOutfitsEmptyOrError.setText(lastErrorMessage.isEmpty() ? "Failed to load saved outfits." : lastErrorMessage);
            tvOutfitsEmptyOrError.setVisibility(View.VISIBLE);
            return;
        }

        if (outfitList.isEmpty()) {
            recyclerView.setVisibility(View.INVISIBLE);
            tvOutfitsEmptyOrError.setTextColor(Color.parseColor("#666666"));
            tvOutfitsEmptyOrError.setText("No saved outfits yet. Generate an outfit to save your first look!");
            tvOutfitsEmptyOrError.setVisibility(View.VISIBLE);
        } else {
            tvOutfitsEmptyOrError.setVisibility(View.GONE);
            recyclerView.setVisibility(View.VISIBLE);
        }
    }

    private void fetchData() {
        setLoadingState(true);
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

        // First fetch all items to build map for item names/details
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(@NonNull Call<List<ClothingItem>> call, @NonNull Response<List<ClothingItem>> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragOutfits.this, response)) {
                    return;
                }
                if (response.isSuccessful() && response.body() != null) {
                    itemMap.clear();
                    for (ClothingItem item : response.body()) {
                        itemMap.put(item.getId(), item);
                    }
                }
                // Now fetch outfits
                fetchOutfits(apiService);
            }

            @Override
            public void onFailure(@NonNull Call<List<ClothingItem>> call, @NonNull Throwable t) {
                // Even if items fail, still fetch outfits
                fetchOutfits(apiService);
            }
        });
    }

    private void fetchOutfits(ApiService apiService) {
        apiService.getOutfits().enqueue(new Callback<List<OutfitRead>>() {
            @Override
            public void onResponse(@NonNull Call<List<OutfitRead>> call, @NonNull Response<List<OutfitRead>> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragOutfits.this, response)) {
                    return;
                }
                if (response.isSuccessful() && response.body() != null) {
                    ApiErrorHelper.runOnMainIfAlive(FragOutfits.this, () -> {
                        hasLoadError = false;
                        lastErrorMessage = "";
                        outfitList.clear();
                        outfitList.addAll(response.body());
                        adapter.updateData(outfitList, itemMap);
                        setLoadingState(false);
                    });
                } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Failed to load outfits");
                    ApiErrorHelper.runOnMainIfAlive(FragOutfits.this, () -> {
                        hasLoadError = true;
                        lastErrorMessage = errorMsg;
                        setLoadingState(false);
                        ApiErrorHelper.showToastSafe(FragOutfits.this, errorMsg);
                    });
                }
            }

            @Override
            public void onFailure(@NonNull Call<List<OutfitRead>> call, @NonNull Throwable t) {
                String netMsg = ApiErrorHelper.getNetworkErrorMessage(t);
                ApiErrorHelper.runOnMainIfAlive(FragOutfits.this, () -> {
                    hasLoadError = true;
                    lastErrorMessage = netMsg;
                    setLoadingState(false);
                    ApiErrorHelper.showToastSafe(FragOutfits.this, netMsg);
                });
            }
        });
    }

    private void deleteOutfitFromBackend(int outfitId) {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.deleteOutfit(outfitId).enqueue(new Callback<Void>() {
            @Override
            public void onResponse(@NonNull Call<Void> call, @NonNull Response<Void> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragOutfits.this, response)) {
                    return;
                }
                if (response.isSuccessful()) {
                    ApiErrorHelper.showToastSafe(FragOutfits.this, "Outfit deleted");
                    fetchData();
                } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Failed to delete outfit");
                    ApiErrorHelper.showToastSafe(FragOutfits.this, errorMsg);
                }
            }

            @Override
            public void onFailure(@NonNull Call<Void> call, @NonNull Throwable t) {
                ApiErrorHelper.showToastSafe(FragOutfits.this, ApiErrorHelper.getNetworkErrorMessage(t));
            }
        });
    }
}
