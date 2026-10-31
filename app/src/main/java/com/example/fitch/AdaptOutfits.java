package com.example.fitch;

import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;
import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.List;
import java.util.Locale;
import java.util.Map;

public class AdaptOutfits extends RecyclerView.Adapter<AdaptOutfits.ViewHolder> {

    public interface OnOutfitListener {
        void onDeleteClick(OutfitRead outfit);
    }

    private List<OutfitRead> outfitList;
    private Map<Integer, ClothingItem> itemMap;
    private final OnOutfitListener listener;

    public AdaptOutfits(List<OutfitRead> outfitList, Map<Integer, ClothingItem> itemMap, OnOutfitListener listener) {
        this.outfitList = outfitList;
        this.itemMap = itemMap;
        this.listener = listener;
    }

    public void updateData(List<OutfitRead> newOutfits, Map<Integer, ClothingItem> newItemMap) {
        this.outfitList = newOutfits;
        this.itemMap = newItemMap;
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public ViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_outfit_card, parent, false);
        return new ViewHolder(view);
    }

    @Override
    public void onBindViewHolder(@NonNull ViewHolder holder, int position) {
        OutfitRead outfit = outfitList.get(position);
        holder.tvOutfitName.setText(outfit.getOutfitName());
        
        String dateStr = outfit.getCreatedAt();
        if (dateStr != null && !dateStr.isEmpty()) {
            try {
                if (dateStr.contains("T")) {
                    String[] parts = dateStr.split("T")[0].split("-");
                    if (parts.length == 3) {
                        int year = Integer.parseInt(parts[0]);
                        int month = Integer.parseInt(parts[1]);
                        int day = Integer.parseInt(parts[2]);
                        SimpleDateFormat sdf = new SimpleDateFormat("MMM dd, yyyy", Locale.getDefault());
                        Calendar cal = Calendar.getInstance();
                        cal.set(year, month - 1, day);
                        dateStr = sdf.format(cal.getTime());
                    }
                }
            } catch (Exception e) {
                e.printStackTrace();
            }
        }
        holder.tvOutfitDate.setText("Created: " + dateStr);

        StringBuilder itemsDesc = new StringBuilder("Items: ");
        List<Integer> itemIds = outfit.getItemIds();
        if (itemIds != null) {
            for (int i = 0; i < itemIds.size(); i++) {
                int id = itemIds.get(i);
                if (itemMap != null && itemMap.containsKey(id)) {
                    ClothingItem item = itemMap.get(id);
                    itemsDesc.append(item.getItemName()).append(" (").append(item.getCategory()).append(")");
                } else {
                    itemsDesc.append("Item #").append(id);
                }
                if (i < itemIds.size() - 1) {
                    itemsDesc.append(", ");
                }
            }
        }
        holder.tvOutfitItems.setText(itemsDesc.toString());

        holder.btnDeleteOutfit.setOnClickListener(v -> {
            if (listener != null) {
                listener.onDeleteClick(outfit);
            }
        });
    }

    @Override
    public int getItemCount() {
        return outfitList.size();
    }

    public static class ViewHolder extends RecyclerView.ViewHolder {
        TextView tvOutfitName;
        TextView tvOutfitDate;
        TextView tvOutfitItems;
        ImageView btnDeleteOutfit;

        public ViewHolder(@NonNull View itemView) {
            super(itemView);
            tvOutfitName = itemView.findViewById(R.id.tvOutfitName);
            tvOutfitDate = itemView.findViewById(R.id.tvOutfitDate);
            tvOutfitItems = itemView.findViewById(R.id.tvOutfitItems);
            btnDeleteOutfit = itemView.findViewById(R.id.btnDeleteOutfit);
        }
    }
}
