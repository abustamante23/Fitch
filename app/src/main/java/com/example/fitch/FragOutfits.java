package com.example.fitch;

import android.app.AlertDialog;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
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
    private final List<OutfitRead> outfitList = new ArrayList<>();
    private final Map<Integer, ClothingItem> itemMap = new HashMap<>();

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_outfits, container, false);

        recyclerView = view.findViewById(R.id.recyclerViewOutfits);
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

    private void fetchData() {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

        // First fetch all items to build map for item names/details
        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(@NonNull Call<List<ClothingItem>> call, @NonNull Response<List<ClothingItem>> response) {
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
                if (response.isSuccessful() && response.body() != null) {
                    if (isAdded() && getActivity() != null) {
                        requireActivity().runOnUiThread(() -> {
                            outfitList.clear();
                            outfitList.addAll(response.body());
                            adapter.updateData(outfitList, itemMap);
                        });
                    }
                } else {
                    if (isAdded() && getActivity() != null) {
                        requireActivity().runOnUiThread(() -> {
                            if (response.code() == 401) {
                                AuthManager.clearToken(getContext());
                                if (getView() != null) {
                                    Navigation.findNavController(getView()).navigate(R.id.navigation_login);
                                }
                            } else {
                                Toast.makeText(getContext(), "Failed to load outfits: " + response.code(), Toast.LENGTH_SHORT).show();
                            }
                        });
                    }
                }
            }

            @Override
            public void onFailure(@NonNull Call<List<OutfitRead>> call, @NonNull Throwable t) {
                if (isAdded() && getActivity() != null) {
                    requireActivity().runOnUiThread(() -> {
                        Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                    });
                }
            }
        });
    }

    private void deleteOutfitFromBackend(int outfitId) {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.deleteOutfit(outfitId).enqueue(new Callback<Void>() {
            @Override
            public void onResponse(@NonNull Call<Void> call, @NonNull Response<Void> response) {
                if (response.isSuccessful()) {
                    Toast.makeText(getContext(), "Outfit deleted", Toast.LENGTH_SHORT).show();
                    fetchData();
                } else {
                    Toast.makeText(getContext(), "Failed to delete outfit", Toast.LENGTH_SHORT).show();
                }
            }

            @Override
            public void onFailure(@NonNull Call<Void> call, @NonNull Throwable t) {
                Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
            }
        });
    }
}
